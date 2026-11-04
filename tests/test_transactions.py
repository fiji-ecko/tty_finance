from decimal import Decimal

import pytest

from core.exceptions import ConflictError, NotFoundError, ValidationError
from db.models import Kind
from db.queries import (
    TransactionInput,
    create_transaction,
    create_user,
    delete_account,
    get_account_balance,
    list_categories,
)


async def test_transaction_kind_must_match_category(
    db_session,
    user,
    account,
    expense_category,
):
    with pytest.raises(ValidationError):
        await create_transaction(
            db_session,
            user.id,
            TransactionInput(
                name="Wrong kind",
                amount=Decimal("10"),
                kind=Kind.INCOME,
                account_id=account.id,
                category_id=expense_category.id,
            ),
        )


async def test_cannot_use_another_users_category(
    db_session,
    user,
    account,
):
    other = await create_user(db_session, "other_user", "secret123")
    other_categories = await list_categories(db_session, other.id)
    other_food = next(
        category for category in other_categories if category.name == "Food"
    )

    with pytest.raises(NotFoundError):
        await create_transaction(
            db_session,
            user.id,
            TransactionInput(
                name="Alien category",
                amount=Decimal("10"),
                kind=Kind.EXPENSE,
                account_id=account.id,
                category_id=other_food.id,
            ),
        )


async def test_balance_is_income_minus_expense(
    db_session,
    user,
    account,
    income_category,
    expense_category,
):
    await create_transaction(
        db_session,
        user.id,
        TransactionInput(
            name="Salary",
            amount=Decimal("50000"),
            kind=Kind.INCOME,
            account_id=account.id,
            category_id=income_category.id,
        ),
    )
    await create_transaction(
        db_session,
        user.id,
        TransactionInput(
            name="Bread",
            amount=Decimal("350.50"),
            kind=Kind.EXPENSE,
            account_id=account.id,
            category_id=expense_category.id,
        ),
    )

    balance = await get_account_balance(db_session, account.id, user.id)

    assert balance == Decimal("49649.50")


async def test_cannot_delete_account_with_transactions(
    db_session,
    user,
    account,
    expense_category,
):
    await create_transaction(
        db_session,
        user.id,
        TransactionInput(
            name="Bread",
            amount=Decimal("10"),
            kind=Kind.EXPENSE,
            account_id=account.id,
            category_id=expense_category.id,
        ),
    )

    with pytest.raises(ConflictError):
        await delete_account(db_session, account.id, user.id)
