from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.security import hash_password
from db.models import Category, Currency, Kind, Role, User

DEFAULT_CURRENCIES: tuple[dict[str, object], ...] = (
    {"code": "RUB", "name": "Russian ruble", "symbol": "₽", "fraction_digits": 2},
    {"code": "USD", "name": "USA dollar", "symbol": "$", "fraction_digits": 2},
    {"code": "EUR", "name": "Euro", "symbol": "€", "fraction_digits": 2},
)

DEFAULT_CATEGORIES: tuple[tuple[Kind, str], ...] = (
    (Kind.EXPENSE, "Food"),
    (Kind.EXPENSE, "Transport"),
    (Kind.EXPENSE, "Housing"),
    (Kind.EXPENSE, "Entertainment"),
    (Kind.EXPENSE, "Health"),
    (Kind.INCOME, "Salary"),
    (Kind.INCOME, "Gifts"),
)


async def seed_currencies(session: AsyncSession) -> list[Currency]:
    """Ensure base currencies exist. Safe to run multiple times."""
    stmt = (
        pg_insert(Currency)
        .values(list(DEFAULT_CURRENCIES))
        .on_conflict_do_nothing(index_elements=[Currency.code])
    )
    await session.execute(stmt)
    await session.flush()
    codes = [str(item["code"]) for item in DEFAULT_CURRENCIES]
    result = await session.scalars(
        select(Currency)
        .where(Currency.code.in_(codes))
        .order_by(Currency.code),
    )
    return list(result.all())


async def seed_user_categories(
    session: AsyncSession,
    user_id: int,
) -> list[Category]:
    """Create starter categories for a user. Safe to run multiple times."""
    rows = [
        {"user_id": user_id, "kind": kind, "name": name}
        for kind, name in DEFAULT_CATEGORIES
    ]
    stmt = (
        pg_insert(Category)
        .values(rows)
        .on_conflict_do_nothing(
            index_elements=[Category.user_id, Category.kind, Category.name],
        )
    )
    await session.execute(stmt)
    await session.flush()
    result = await session.scalars(
        select(Category)
        .where(Category.user_id == user_id)
        .order_by(Category.kind, Category.name),
    )
    return list(result.all())


async def seed_admin_user(
    session: AsyncSession,
    username: str = "admin",
    password: str = "admin",
) -> User:
    """Ensure the default administrator account exists."""
    user = await session.scalar(select(User).where(User.username == username))
    if user is None:
        user = User(
            username=username,
            password_hash=hash_password(password),
            role=Role.ADMIN,
        )
        session.add(user)
        await session.flush()
    elif user.role != Role.ADMIN:
        user.role = Role.ADMIN
        await session.flush()

    await seed_user_categories(session, user.id)
    return user
