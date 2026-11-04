import os

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from db.models import Base
from db.queries import create_account, create_user, list_categories
from db.seed import seed_currencies

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg:///tty_finance_test",
)


@pytest_asyncio.fixture(scope="session")
async def engine():
    test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    # Make an empty test database usable without a manual migration step.
    async with test_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield test_engine
    await test_engine.dispose()


@pytest_asyncio.fixture
async def db_session(engine):
    """Function-scoped session wrapped in a transaction that is rolled back."""
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(bind=connection, expire_on_commit=False)
        try:
            await seed_currencies(session)
            yield session
        finally:
            await session.close()
            if transaction.is_active:
                await transaction.rollback()


@pytest_asyncio.fixture
async def user(db_session):
    return await create_user(db_session, "test_user", "secret123")


@pytest_asyncio.fixture
async def account(db_session, user):
    return await create_account(db_session, user.id, "Cash", "RUB")


@pytest_asyncio.fixture
async def expense_category(db_session, user):
    categories = await list_categories(db_session, user.id)
    return next(category for category in categories if category.name == "Food")


@pytest_asyncio.fixture
async def income_category(db_session, user):
    categories = await list_categories(db_session, user.id)
    return next(category for category in categories if category.name == "Salary")
