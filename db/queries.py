from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, delete as sa_delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from core.exceptions import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from core.security import hash_password, needs_rehash, verify_password
from db.models import (
    Account,
    Category,
    Currency,
    Kind,
    Role,
    SpendingPlace,
    Transaction,
    User,
)
from db.seed import seed_user_categories

ZERO = Decimal("0")


class TransactionInput(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    amount: Decimal = Field(gt=0)
    kind: Kind
    account_id: int
    category_id: int
    spending_place_id: int | None = None
    created_at: datetime | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Transaction description cannot be empty")
        return cleaned


@dataclass(frozen=True, slots=True)
class AccountSummary:
    account: Account
    income: Decimal
    expense: Decimal
    balance: Decimal


@dataclass(frozen=True, slots=True)
class CategoryTotal:
    category: Category
    total: Decimal
    count: int


def _clean_name(value: str, field_label: str, *, max_length: int = 55) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValidationError(f"{field_label} cannot be empty")
    if len(cleaned) > max_length:
        raise ValidationError(
            f"{field_label} cannot be longer than {max_length} characters",
        )
    return cleaned


def _quantize_for_currency(amount: Decimal, currency: Currency) -> Decimal:
    if amount <= ZERO:
        raise ValidationError("Amount must be greater than zero")
    quantum = Decimal(10) ** (-currency.fraction_digits)
    if amount.as_tuple().exponent < -currency.fraction_digits:
        raise ValidationError(
            f"Currency {currency.code} supports at most "
            f"{currency.fraction_digits} decimal places",
        )
    return amount.quantize(quantum)


# Users & authentication


async def create_user(
    session: AsyncSession,
    username: str,
    password: str,
    *,
    role: Role = Role.USER,
    with_default_categories: bool = True,
) -> User:
    cleaned_username = _clean_name(username, "Username")
    if len(password) < 4:
        raise ValidationError("Password must be at least 4 characters long")

    existing = await session.scalar(
        select(User).where(User.username == cleaned_username),
    )
    if existing is not None:
        raise ConflictError(f"User '{cleaned_username}' already exists")

    user = User(
        username=cleaned_username,
        password_hash=hash_password(password),
        role=role,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            f"User '{cleaned_username}' already exists",
        ) from exc

    if with_default_categories:
        await seed_user_categories(session, user.id)

    return user


async def authenticate_user(
    session: AsyncSession,
    username: str,
    password: str,
) -> User:
    cleaned = username.strip()
    user = await session.scalar(select(User).where(User.username == cleaned))
    if user is None or not verify_password(password, user.password_hash):
        raise AuthenticationError("Incorrect username or password")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        await session.flush()

    return user


async def get_user(session: AsyncSession, user_id: int) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundError(f"User #{user_id} not found")
    return user


async def list_users(session: AsyncSession) -> list[User]:
    result = await session.scalars(select(User).order_by(User.username))
    return list(result.all())


async def _count_admins(session: AsyncSession) -> int:
    count = await session.scalar(
        select(func.count(User.id)).where(User.role == Role.ADMIN),
    )
    return int(count or 0)


async def update_user(
    session: AsyncSession,
    user_id: int,
    *,
    username: str | None = None,
    password: str | None = None,
    role: Role | None = None,
) -> User:
    user = await get_user(session, user_id)

    if username is not None:
        cleaned_username = _clean_name(username, "Username")
        if cleaned_username != user.username:
            existing = await session.scalar(
                select(User).where(
                    User.username == cleaned_username,
                    User.id != user.id,
                ),
            )
            if existing is not None:
                raise ConflictError(f"User '{cleaned_username}' already exists")
            user.username = cleaned_username

    if password is not None and password != "":
        if len(password) < 4:
            raise ValidationError("Password must be at least 4 characters long")
        user.password_hash = hash_password(password)

    if role is not None and role != user.role:
        if user.role == Role.ADMIN and role != Role.ADMIN:
            if await _count_admins(session) <= 1:
                raise ConflictError("Cannot demote the last administrator")
        user.role = role

    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError("User with this username already exists") from exc

    return user


async def delete_user(
    session: AsyncSession,
    user_id: int,
    *,
    actor_user_id: int | None = None,
) -> None:
    if actor_user_id is not None and user_id == actor_user_id:
        raise ConflictError("You cannot delete your own account")

    user = await get_user(session, user_id)
    if user.role == Role.ADMIN and await _count_admins(session) <= 1:
        raise ConflictError("Cannot delete the last administrator")

    account_ids = select(Account.id).where(Account.user_id == user.id)
    await session.execute(
        sa_delete(Transaction).where(Transaction.account_id.in_(account_ids)),
    )
    await session.delete(user)
    await session.flush()


# Currencies


async def list_currencies(session: AsyncSession) -> list[Currency]:
    result = await session.scalars(select(Currency).order_by(Currency.code))
    return list(result.all())


async def get_currency_by_code(session: AsyncSession, code: str) -> Currency:
    normalized = code.strip().upper()
    currency = await session.scalar(
        select(Currency).where(Currency.code == normalized),
    )
    if currency is None:
        raise NotFoundError(f"Currency '{normalized}' not found")
    return currency


async def create_currency(
    session: AsyncSession,
    code: str,
    name: str,
    symbol: str,
    *,
    fraction_digits: int = 2,
) -> Currency:
    normalized_code = code.strip().upper()
    if len(normalized_code) != 3 or not normalized_code.isalpha():
        raise ValidationError(
            "Currency code must consist of 3 Latin letters",
        )
    if not 0 <= fraction_digits <= 4:
        raise ValidationError("fraction_digits must be in range 0..4")

    cleaned_name = _clean_name(name, "Currency name")
    cleaned_symbol = _clean_name(symbol, "Currency symbol", max_length=8)

    currency = Currency(
        code=normalized_code,
        name=cleaned_name,
        symbol=cleaned_symbol,
        fraction_digits=fraction_digits,
    )
    session.add(currency)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            f"Currency '{normalized_code}' already exists",
        ) from exc
    return currency


# Accounts


async def create_account(
    session: AsyncSession,
    user_id: int,
    name: str,
    currency_code_or_id: str | int,
) -> Account:
    user = await get_user(session, user_id)
    cleaned_name = _clean_name(name, "Account name")

    if isinstance(currency_code_or_id, int):
        currency = await session.get(Currency, currency_code_or_id)
        if currency is None:
            raise NotFoundError(f"Currency #{currency_code_or_id} not found")
    else:
        currency = await get_currency_by_code(session, currency_code_or_id)

    account = Account(user=user, name=cleaned_name, currency=currency)
    session.add(account)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            f"Account '{cleaned_name}' already exists with the user",
        ) from exc
    return account


async def get_account_for_user(
    session: AsyncSession,
    account_id: int,
    user_id: int,
) -> Account:
    account = await session.scalar(
        select(Account)
        .options(joinedload(Account.currency))
        .where(Account.id == account_id, Account.user_id == user_id),
    )
    if account is None:
        raise NotFoundError(f"Account #{account_id} not found")
    return account


async def update_account(
    session: AsyncSession,
    account_id: int,
    user_id: int,
    *,
    name: str,
    currency_code_or_id: str | int,
) -> Account:
    account = await get_account_for_user(session, account_id, user_id)
    cleaned_name = _clean_name(name, "Account name")

    if isinstance(currency_code_or_id, int):
        currency = await session.get(Currency, currency_code_or_id)
        if currency is None:
            raise NotFoundError(f"Currency #{currency_code_or_id} not found")
    else:
        currency = await get_currency_by_code(session, currency_code_or_id)

    account.name = cleaned_name
    account.currency = currency
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            f"Account '{cleaned_name}' already exists with the user",
        ) from exc
    return account


async def list_accounts(session: AsyncSession, user_id: int) -> list[Account]:
    result = await session.scalars(
        select(Account)
        .options(joinedload(Account.currency))
        .where(Account.user_id == user_id)
        .order_by(Account.name),
    )
    return list(result.all())


async def delete_account(
    session: AsyncSession,
    account_id: int,
    user_id: int,
) -> None:
    account = await get_account_for_user(session, account_id, user_id)
    has_tx = await session.scalar(
        select(Transaction.id)
        .where(Transaction.account_id == account.id)
        .limit(1),
    )
    if has_tx is not None:
        raise ConflictError(
            f"Cannot delete account '{account.name}': it has transactions",
        )
    await session.delete(account)
    await session.flush()


# Categories


async def create_category(
    session: AsyncSession,
    user_id: int,
    name: str,
    kind: Kind = Kind.EXPENSE,
) -> Category:
    user = await get_user(session, user_id)
    cleaned_name = _clean_name(name, "Category name")

    category = Category(user=user, name=cleaned_name, kind=kind)
    session.add(category)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            f"Category '{cleaned_name}' ({kind.value}) already exists",
        ) from exc
    return category


async def get_category_for_user(
    session: AsyncSession,
    category_id: int,
    user_id: int,
) -> Category:
    category = await session.scalar(
        select(Category).where(
            Category.id == category_id,
            Category.user_id == user_id,
        ),
    )
    if category is None:
        raise NotFoundError(f"Category #{category_id} not found")
    return category


async def list_categories(
    session: AsyncSession,
    user_id: int,
    *,
    kind: Kind | None = None,
) -> list[Category]:
    stmt = select(Category).where(Category.user_id == user_id)
    if kind is not None:
        stmt = stmt.where(Category.kind == kind)
    stmt = stmt.order_by(Category.kind, Category.name)
    result = await session.scalars(stmt)
    return list(result.all())


async def delete_category(
    session: AsyncSession,
    category_id: int,
    user_id: int,
) -> None:
    category = await get_category_for_user(session, category_id, user_id)
    has_tx = await session.scalar(
        select(Transaction.id)
        .where(Transaction.category_id == category.id)
        .limit(1),
    )
    if has_tx is not None:
        raise ConflictError(
            f"Cannot delete category '{category.name}': it has transactions",
        )
    await session.delete(category)
    await session.flush()


# Spending places


async def create_spending_place(
    session: AsyncSession,
    user_id: int,
    name: str,
) -> SpendingPlace:
    user = await get_user(session, user_id)
    cleaned_name = _clean_name(name, "Spending place name")

    place = SpendingPlace(user=user, name=cleaned_name)
    session.add(place)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            f"Spending place '{cleaned_name}' already exists",
        ) from exc
    return place


async def get_spending_place_for_user(
    session: AsyncSession,
    spending_place_id: int,
    user_id: int,
) -> SpendingPlace:
    place = await session.scalar(
        select(SpendingPlace).where(
            SpendingPlace.id == spending_place_id,
            SpendingPlace.user_id == user_id,
        ),
    )
    if place is None:
        raise NotFoundError(f"Spending place #{spending_place_id} not found")
    return place


async def list_spending_places(
    session: AsyncSession,
    user_id: int,
) -> list[SpendingPlace]:
    result = await session.scalars(
        select(SpendingPlace)
        .where(SpendingPlace.user_id == user_id)
        .order_by(SpendingPlace.name),
    )
    return list(result.all())


async def delete_spending_place(
    session: AsyncSession,
    spending_place_id: int,
    user_id: int,
) -> None:
    place = await get_spending_place_for_user(session, spending_place_id, user_id)
    await session.delete(place)
    await session.flush()


# Transactions


async def create_transaction(
    session: AsyncSession,
    user_id: int,
    data: TransactionInput,
) -> Transaction:
    account = await get_account_for_user(session, data.account_id, user_id)
    category = await get_category_for_user(session, data.category_id, user_id)

    if category.kind != data.kind:
        raise ValidationError(
            f"Category '{category.name}' has kind '{category.kind.value}', "
            f"but the transaction has kind '{data.kind.value}'",
        )

    place = None
    if data.spending_place_id is not None:
        place = await get_spending_place_for_user(
            session,
            data.spending_place_id,
            user_id,
        )

    amount = _quantize_for_currency(data.amount, account.currency)

    tx = Transaction(
        name=data.name,
        amount=amount,
        kind=data.kind,
        account=account,
        category=category,
        spending_place=place,
    )
    if data.created_at is not None:
        tx.created_at = data.created_at

    session.add(tx)
    await session.flush()
    return tx


async def get_transaction_for_user(
    session: AsyncSession,
    transaction_id: int,
    user_id: int,
) -> Transaction:
    tx = await session.scalar(
        select(Transaction)
        .join(Account, Transaction.account_id == Account.id)
        .options(
            joinedload(Transaction.account).joinedload(Account.currency),
            joinedload(Transaction.category),
            joinedload(Transaction.spending_place),
        )
        .where(Transaction.id == transaction_id, Account.user_id == user_id),
    )
    if tx is None:
        raise NotFoundError(f"Transaction #{transaction_id} not found")
    return tx


async def update_transaction(
    session: AsyncSession,
    transaction_id: int,
    user_id: int,
    data: TransactionInput,
) -> Transaction:
    tx = await get_transaction_for_user(session, transaction_id, user_id)
    account = await get_account_for_user(session, data.account_id, user_id)
    category = await get_category_for_user(session, data.category_id, user_id)

    if category.kind != data.kind:
        raise ValidationError(
            f"Category '{category.name}' has kind '{category.kind.value}', "
            f"but the transaction has kind '{data.kind.value}'",
        )

    place = None
    if data.spending_place_id is not None:
        place = await get_spending_place_for_user(
            session,
            data.spending_place_id,
            user_id,
        )

    amount = _quantize_for_currency(data.amount, account.currency)

    tx.name = data.name
    tx.amount = amount
    tx.kind = data.kind
    tx.account = account
    tx.category = category
    tx.spending_place = place
    if data.created_at is not None:
        tx.created_at = data.created_at

    await session.flush()
    return tx


async def delete_transaction(
    session: AsyncSession,
    transaction_id: int,
    user_id: int,
) -> None:
    tx = await get_transaction_for_user(session, transaction_id, user_id)
    await session.delete(tx)
    await session.flush()


async def list_transactions(
    session: AsyncSession,
    user_id: int,
    *,
    account_id: int | None = None,
    category_id: int | None = None,
    kind: Kind | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Transaction]:
    stmt = (
        select(Transaction)
        .join(Account, Transaction.account_id == Account.id)
        .options(
            joinedload(Transaction.account).joinedload(Account.currency),
            joinedload(Transaction.category),
            joinedload(Transaction.spending_place),
        )
        .where(Account.user_id == user_id)
    )

    if account_id is not None:
        stmt = stmt.where(Transaction.account_id == account_id)
    if category_id is not None:
        stmt = stmt.where(Transaction.category_id == category_id)
    if kind is not None:
        stmt = stmt.where(Transaction.kind == kind)
    if date_from is not None:
        stmt = stmt.where(Transaction.created_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(Transaction.created_at <= date_to)

    stmt = (
        stmt.order_by(Transaction.created_at.desc(), Transaction.id.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await session.scalars(stmt)
    return list(result.all())


# Aggregations & balances


async def get_account_balance(
    session: AsyncSession,
    account_id: int,
    user_id: int,
) -> Decimal:
    account = await get_account_for_user(session, account_id, user_id)
    signed_amount = case(
        (Transaction.kind == Kind.INCOME, Transaction.amount),
        else_=-Transaction.amount,
    )
    raw = await session.scalar(
        select(func.coalesce(func.sum(signed_amount), ZERO)).where(
            Transaction.account_id == account.id,
        ),
    )
    total = Decimal(raw or ZERO)
    quantum = Decimal(10) ** (-account.currency.fraction_digits)
    return total.quantize(quantum)


async def list_account_summaries(
    session: AsyncSession,
    user_id: int,
) -> list[AccountSummary]:
    accounts = await list_accounts(session, user_id)
    if not accounts:
        return []

    income_expr = func.coalesce(
        func.sum(
            case(
                (Transaction.kind == Kind.INCOME, Transaction.amount),
                else_=ZERO,
            ),
        ),
        ZERO,
    )
    expense_expr = func.coalesce(
        func.sum(
            case(
                (Transaction.kind == Kind.EXPENSE, Transaction.amount),
                else_=ZERO,
            ),
        ),
        ZERO,
    )

    rows = (
        await session.execute(
            select(
                Transaction.account_id,
                income_expr.label("income"),
                expense_expr.label("expense"),
            )
            .join(Account, Transaction.account_id == Account.id)
            .where(Account.user_id == user_id)
            .group_by(Transaction.account_id),
        )
    ).all()
    totals_by_account = {
        row.account_id: (Decimal(row.income), Decimal(row.expense))
        for row in rows
    }

    summaries: list[AccountSummary] = []
    for account in accounts:
        quantum = Decimal(10) ** (-account.currency.fraction_digits)
        inc, exp = totals_by_account.get(account.id, (ZERO, ZERO))
        inc_q = inc.quantize(quantum)
        exp_q = exp.quantize(quantum)
        summaries.append(
            AccountSummary(
                account=account,
                income=inc_q,
                expense=exp_q,
                balance=(inc_q - exp_q).quantize(quantum),
            ),
        )
    return summaries


async def get_totals_by_category(
    session: AsyncSession,
    user_id: int,
    *,
    account_id: int | None = None,
    kind: Kind | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> list[CategoryTotal]:
    total_expr = func.coalesce(func.sum(Transaction.amount), ZERO).label("total")
    count_expr = func.count(Transaction.id).label("cnt")

    stmt = (
        select(Category, total_expr, count_expr)
        .join(Transaction, Transaction.category_id == Category.id)
        .join(Account, Transaction.account_id == Account.id)
        .where(Category.user_id == user_id, Account.user_id == user_id)
    )
    if account_id is not None:
        stmt = stmt.where(Transaction.account_id == account_id)
    if kind is not None:
        stmt = stmt.where(Transaction.kind == kind)
    if date_from is not None:
        stmt = stmt.where(Transaction.created_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(Transaction.created_at <= date_to)

    stmt = stmt.group_by(Category.id).order_by(total_expr.desc())
    rows = (await session.execute(stmt)).all()
    return [
        CategoryTotal(
            category=row[0],
            total=Decimal(row.total),
            count=int(row.cnt),
        )
        for row in rows
    ]
