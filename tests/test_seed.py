from db.queries import create_user, list_categories, list_currencies
from db.seed import seed_currencies


async def test_seed_currencies_is_idempotent(db_session):
    before = {currency.code for currency in await list_currencies(db_session)}

    await seed_currencies(db_session)

    after = {currency.code for currency in await list_currencies(db_session)}
    assert {"EUR", "RUB", "USD"} <= before
    assert after == before


async def test_new_user_gets_default_categories(db_session):
    user = await create_user(
        db_session,
        "alice",
        "secret123",
        with_default_categories=True,
    )

    categories = await list_categories(db_session, user.id)
    names = {category.name for category in categories}

    assert {"Food", "Salary"} <= names
    assert all(category.user_id == user.id for category in categories)
