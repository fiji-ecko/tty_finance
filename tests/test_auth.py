import pytest

from core.exceptions import AuthenticationError
from db.queries import authenticate_user, create_user


async def test_authenticate_user_with_correct_password(db_session):
    user = await create_user(db_session, "alice", "secret123")

    authenticated = await authenticate_user(db_session, "alice", "secret123")

    assert authenticated.id == user.id


async def test_authenticate_user_with_wrong_password(db_session):
    await create_user(db_session, "alice", "secret123")

    with pytest.raises(AuthenticationError):
        await authenticate_user(db_session, "alice", "wrong")


async def test_authenticate_unknown_user(db_session):
    with pytest.raises(AuthenticationError):
        await authenticate_user(db_session, "unknown", "secret123")
