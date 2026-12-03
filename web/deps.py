from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import (
    AuthenticationError,
    DomainError,
    PermissionDeniedError,
)
from db import Role, User, get_user, session_scope


async def get_db() -> AsyncIterator[AsyncSession]:
    async with session_scope() as session:
        yield session


DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(request: Request, db: DbSession) -> User:
    user_id = request.session.get("user_id")
    if user_id is None:
        raise AuthenticationError("Войдите в систему, чтобы продолжить")

    try:
        user = await get_user(db, int(user_id))
    except (DomainError, TypeError, ValueError) as exc:
        request.session.clear()
        raise AuthenticationError("Войдите в систему, чтобы продолжить") from exc

    request.state.user = user
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_target_user(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
) -> User:
    """Return the user whose data is currently being viewed/managed.

    For regular users this is always ``current_user``. Administrators may
    inspect and edit another user's accounts and transactions by selecting a
    target user stored in the session.
    """
    if current_user.role != Role.ADMIN:
        request.state.target_user = current_user
        return current_user

    target_id = request.session.get("target_user_id")
    if target_id is None or int(target_id) == current_user.id:
        request.state.target_user = current_user
        return current_user

    try:
        target = await get_user(db, int(target_id))
    except (DomainError, TypeError, ValueError):
        request.session.pop("target_user_id", None)
        request.state.target_user = current_user
        return current_user

    request.state.target_user = target
    return target


TargetUser = Annotated[User, Depends(get_target_user)]


async def require_admin(current_user: CurrentUser) -> User:
    if current_user.role != Role.ADMIN:
        raise PermissionDeniedError("Доступ только для администратора")
    return current_user


AdminUser = Annotated[User, Depends(require_admin)]


def flash(request: Request, message: str, category: str = "info") -> None:
    messages = list(request.session.get("_flashes", []))
    messages.append({"message": message, "category": category})
    request.session["_flashes"] = messages


def pop_flashes(request: Request) -> list[dict[str, str]]:
    return request.session.pop("_flashes", [])
