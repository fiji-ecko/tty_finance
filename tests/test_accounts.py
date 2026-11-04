import pytest

from core.exceptions import ConflictError
from db.queries import create_account, create_user


async def test_account_names_are_unique_per_user(db_session):
    user = await create_user(db_session, "alice", "secret123")
    await create_account(db_session, user.id, "Cash", "RUB")

    with pytest.raises(ConflictError):
        await create_account(db_session, user.id, "Cash", "RUB")


async def test_same_account_name_allowed_for_different_users(db_session):
    alice = await create_user(db_session, "alice", "secret123")
    bob = await create_user(db_session, "bob", "secret123")

    alice_account = await create_account(db_session, alice.id, "Cash", "RUB")
    bob_account = await create_account(db_session, bob.id, "Cash", "USD")

    assert alice_account.id != bob_account.id
    assert alice_account.currency.code == "RUB"
    assert bob_account.currency.code == "USD"
