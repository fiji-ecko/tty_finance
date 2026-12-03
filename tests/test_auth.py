import pytest

from core.exceptions import AuthenticationError, ConflictError
from db.models import Role
from db.queries import (
    authenticate_user,
    create_user,
    delete_user,
    update_user,
)
from db.seed import seed_admin_user


async def test_authenticate_user_with_correct_password(db_session):
    user = await create_user(db_session, "alice", "secret123")

    authenticated = await authenticate_user(db_session, "alice", "secret123")

    assert authenticated.id == user.id
    assert authenticated.role == Role.USER


async def test_authenticate_user_with_wrong_password(db_session):
    await create_user(db_session, "alice", "secret123")

    with pytest.raises(AuthenticationError):
        await authenticate_user(db_session, "alice", "wrong")


async def test_authenticate_unknown_user(db_session):
    with pytest.raises(AuthenticationError):
        await authenticate_user(db_session, "unknown", "secret123")


async def test_seed_admin_user_creates_admin_with_default_credentials(db_session):
    admin = await seed_admin_user(db_session)

    authenticated = await authenticate_user(db_session, "admin", "admin")

    assert authenticated.id == admin.id
    assert authenticated.role == Role.ADMIN


async def test_update_and_delete_user_protects_last_admin(db_session):
    admin = await seed_admin_user(db_session)
    user = await create_user(db_session, "alice", "secret123")

    with pytest.raises(ConflictError):
        await update_user(db_session, admin.id, role=Role.USER)

    with pytest.raises(ConflictError):
        await delete_user(db_session, admin.id)

    updated = await update_user(
        db_session,
        user.id,
        username="alice_new",
        password="newpassword",
        role=Role.ADMIN,
    )
    assert updated.username == "alice_new"
    assert updated.role == Role.ADMIN

    await delete_user(db_session, user.id, actor_user_id=admin.id)
