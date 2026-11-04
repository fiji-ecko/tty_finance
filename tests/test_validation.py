from decimal import Decimal

import pytest
from pydantic import ValidationError as PydanticValidationError

from core.security import verify_password
from db.models import Kind
from db.queries import TransactionInput


def test_transaction_amount_must_be_positive():
    with pytest.raises(PydanticValidationError):
        TransactionInput(
            name="Lunch",
            amount=Decimal("0"),
            kind=Kind.EXPENSE,
            account_id=1,
            category_id=1,
        )


def test_transaction_name_cannot_be_blank():
    with pytest.raises(PydanticValidationError):
        TransactionInput(
            name="   ",
            amount=Decimal("10"),
            kind=Kind.EXPENSE,
            account_id=1,
            category_id=1,
        )


def test_malformed_password_hash_does_not_crash():
    assert verify_password("secret", "not-a-valid-hash") is False
