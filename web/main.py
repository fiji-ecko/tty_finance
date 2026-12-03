from contextlib import asynccontextmanager
from datetime import date, datetime, time, timezone
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError as PydanticValidationError
from starlette.middleware.sessions import SessionMiddleware

from core.config import settings
from core.exceptions import (
    AuthenticationError, DomainError, PermissionDeniedError, ValidationError,
)
from db import (
    Kind, Role, TransactionInput, authenticate_user, create_account, create_category,
    create_spending_place, create_transaction, create_user, delete_account, 
    delete_category, delete_spending_place, delete_transaction, delete_user, 
    get_account_for_user, get_totals_by_category, get_transaction_for_user,
    get_user, list_account_summaries, list_accounts, list_categories, list_currencies,
    list_spending_places, list_transactions, list_users, seed_admin_user, 
    seed_currencies, session_scope, update_account, update_transaction, update_user,
)
from web.deps import (
    AdminUser, CurrentUser, DbSession, TargetUser, flash, pop_flashes,
)

BASE_DIR = Path(__file__).resolve().parent

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with session_scope() as session:
        await seed_currencies(session)
        await seed_admin_user(session)
    yield


app = FastAPI(title="tty_finance", lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    same_site="lax",
    https_only=False,
)

KIND_OPTIONS = (
    (Kind.EXPENSE.value, "Расход"),
    (Kind.INCOME.value, "Доход"),
)

ROLE_OPTIONS = (
    (Role.USER.value, "Пользователь"),
    (Role.ADMIN.value, "Администратор"),
)


def render(request: Request, name: str, **context):
    current_user = getattr(request.state, "user", None)
    target_user = getattr(request.state, "target_user", current_user)
    context.setdefault("current_user", current_user)
    context.setdefault("target_user", target_user)
    context.setdefault(
        "is_admin",
        bool(current_user and current_user.role == Role.ADMIN),
    )
    context.setdefault(
        "is_managing_other",
        bool(
            current_user
            and target_user
            and current_user.id != target_user.id
        ),
    )
    context.setdefault("flashes", pop_flashes(request))
    return templates.TemplateResponse(request, name, context)


def back_url(request: Request, default: str = "/dashboard") -> str:
    referer = request.headers.get("referer")
    if referer:
        parsed = urlparse(referer)
        if not parsed.netloc or parsed.netloc == request.headers.get("host"):
            path = parsed.path or default
            return f"{path}?{parsed.query}" if parsed.query else path
    return default


def parse_date(value: str | None, *, end_of_day: bool = False) -> datetime | None:
    if not value:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return datetime.combine(
        parsed,
        time.max if end_of_day else time.min,
        tzinfo=timezone.utc,
    )


def parse_kind(value: str | None) -> Kind | None:
    if not value:
        return None
    try:
        return Kind(value)
    except ValueError:
        return None


def parse_role(value: str | None) -> Role | None:
    if not value:
        return None
    try:
        return Role(value)
    except ValueError:
        return None


def parse_optional_int(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


# Exception handlers


@app.exception_handler(AuthenticationError)
async def handle_authentication_error(request: Request, exc: AuthenticationError):
    flash(request, str(exc), "error")
    return RedirectResponse("/login", status_code=303)


@app.exception_handler(PermissionDeniedError)
async def handle_permission_error(
    request: Request,
    exc: PermissionDeniedError,
):
    flash(request, str(exc), "error")
    return RedirectResponse("/dashboard", status_code=303)


@app.exception_handler(DomainError)
async def handle_domain_error(request: Request, exc: DomainError):
    flash(request, str(exc), "error")
    return RedirectResponse(back_url(request), status_code=303)


@app.exception_handler(PydanticValidationError)
async def handle_pydantic_error(
    request: Request,
    exc: PydanticValidationError,
):
    messages = "; ".join(error["msg"] for error in exc.errors())
    flash(request, messages, "error")
    return RedirectResponse(back_url(request), status_code=303)


# Entry and authentication


@app.get("/")
async def index(request: Request):
    if request.session.get("user_id"):
        return RedirectResponse("/dashboard", status_code=303)
    return RedirectResponse("/login", status_code=303)


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if request.session.get("user_id"):
        return RedirectResponse("/dashboard", status_code=303)
    return render(request, "login.html")


@app.post("/login")
async def login(
    request: Request,
    db: DbSession,
    username: str = Form(...),
    password: str = Form(...),
):
    user = await authenticate_user(db, username, password)
    request.session.clear()
    request.session["user_id"] = user.id
    flash(request, f"Добро пожаловать, {user.username}!", "success")
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    if request.session.get("user_id"):
        return RedirectResponse("/dashboard", status_code=303)
    return render(request, "register.html")


@app.post("/register")
async def register(
    request: Request,
    db: DbSession,
    username: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(...),
):
    if password != password_confirm:
        flash(request, "Пароли не совпадают", "error")
        return RedirectResponse("/register", status_code=303)

    user = await create_user(db, username, password)
    request.session.clear()
    request.session["user_id"] = user.id
    flash(request, "Аккаунт создан. Добро пожаловать!", "success")
    return RedirectResponse("/dashboard", status_code=303)


@app.post("/logout")
async def logout(request: Request):
    request.session.clear()
    flash(request, "Вы вышли из аккаунта", "info")
    return RedirectResponse("/login", status_code=303)


# Dashboard


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
):
    summaries = await list_account_summaries(db, target_user.id)
    recent = await list_transactions(db, target_user.id, limit=10)
    return render(
        request,
        "dashboard.html",
        summaries=summaries,
        recent=recent,
    )


# Accounts


@app.get("/accounts", response_class=HTMLResponse)
async def accounts_page(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
):
    summaries = await list_account_summaries(db, target_user.id)
    currencies = await list_currencies(db)
    return render(
        request,
        "accounts.html",
        summaries=summaries,
        currencies=currencies,
    )


@app.post("/accounts")
async def add_account(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    name: str = Form(...),
    currency_code: str = Form(...),
):
    account = await create_account(db, target_user.id, name, currency_code)
    flash(request, f"Счёт «{account.name}» создан", "success")
    return RedirectResponse("/accounts", status_code=303)


@app.get("/accounts/{account_id}/edit", response_class=HTMLResponse)
async def edit_account_page(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    account_id: int,
):
    account = await get_account_for_user(db, account_id, target_user.id)
    currencies = await list_currencies(db)
    return render(
        request,
        "account_edit.html",
        account=account,
        currencies=currencies,
    )


@app.post("/accounts/{account_id}/edit")
async def edit_account(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    account_id: int,
    name: str = Form(...),
    currency_code: str = Form(...),
):
    account = await update_account(
        db,
        account_id,
        target_user.id,
        name=name,
        currency_code_or_id=currency_code,
    )
    flash(request, f"Счёт «{account.name}» обновлён", "success")
    return RedirectResponse("/accounts", status_code=303)


@app.post("/accounts/{account_id}/delete")
async def remove_account(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    account_id: int,
):
    await delete_account(db, account_id, target_user.id)
    flash(request, "Счёт удалён", "success")
    return RedirectResponse("/accounts", status_code=303)


# --- Transactions ---


@app.get("/transactions", response_class=HTMLResponse)
async def transactions_page(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    account_id: int | None = None,
    kind: str = "",
    date_from: str = "",
    date_to: str = "",
):
    accounts = await list_accounts(db, target_user.id)
    selected_kind = parse_kind(kind)
    transactions = await list_transactions(
        db,
        target_user.id,
        account_id=account_id,
        kind=selected_kind,
        date_from=parse_date(date_from),
        date_to=parse_date(date_to, end_of_day=True),
        limit=200,
    )
    return render(
        request,
        "transactions.html",
        transactions=transactions,
        accounts=accounts,
        kinds=KIND_OPTIONS,
        filters={
            "account_id": account_id,
            "kind": selected_kind.value if selected_kind else "",
            "date_from": date_from,
            "date_to": date_to,
        },
    )


@app.get("/transactions/new", response_class=HTMLResponse)
async def new_transaction_page(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
):
    accounts = await list_accounts(db, target_user.id)
    categories = await list_categories(db, target_user.id)
    places = await list_spending_places(db, target_user.id)
    return render(
        request,
        "transaction_form.html",
        transaction=None,
        accounts=accounts,
        categories=categories,
        places=places,
        kinds=KIND_OPTIONS,
        today=date.today().isoformat(),
    )


@app.post("/transactions/new")
async def add_transaction(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    name: str = Form(...),
    amount: str = Form(...),
    kind: str = Form(...),
    account_id: int = Form(...),
    category_id: int = Form(...),
    spending_place_id: str = Form(""),
    created_at: str = Form(""),
):
    data = TransactionInput(
        name=name,
        amount=amount,
        kind=kind,
        account_id=account_id,
        category_id=category_id,
        spending_place_id=parse_optional_int(spending_place_id),
        created_at=parse_date(created_at),
    )
    await create_transaction(db, target_user.id, data)
    flash(request, "Операция добавлена", "success")
    return RedirectResponse("/transactions", status_code=303)


@app.get("/transactions/{transaction_id}/edit", response_class=HTMLResponse)
async def edit_transaction_page(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    transaction_id: int,
):
    tx = await get_transaction_for_user(db, transaction_id, target_user.id)
    accounts = await list_accounts(db, target_user.id)
    categories = await list_categories(db, target_user.id)
    places = await list_spending_places(db, target_user.id)
    return render(
        request,
        "transaction_form.html",
        transaction=tx,
        accounts=accounts,
        categories=categories,
        places=places,
        kinds=KIND_OPTIONS,
        today=tx.created_at.date().isoformat(),
    )


@app.post("/transactions/{transaction_id}/edit")
async def edit_transaction(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    transaction_id: int,
    name: str = Form(...),
    amount: str = Form(...),
    kind: str = Form(...),
    account_id: int = Form(...),
    category_id: int = Form(...),
    spending_place_id: str = Form(""),
    created_at: str = Form(""),
):
    data = TransactionInput(
        name=name,
        amount=amount,
        kind=kind,
        account_id=account_id,
        category_id=category_id,
        spending_place_id=parse_optional_int(spending_place_id),
        created_at=parse_date(created_at),
    )
    await update_transaction(db, transaction_id, target_user.id, data)
    flash(request, "Операция обновлена", "success")
    return RedirectResponse("/transactions", status_code=303)


@app.post("/transactions/{transaction_id}/delete")
async def remove_transaction(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    transaction_id: int,
):
    await delete_transaction(db, transaction_id, target_user.id)
    flash(request, "Операция удалена", "success")
    return RedirectResponse("/transactions", status_code=303)


# --- Categories and spending places ---


@app.get("/categories", response_class=HTMLResponse)
async def categories_page(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
):
    categories = await list_categories(db, target_user.id)
    places = await list_spending_places(db, target_user.id)
    return render(
        request,
        "categories.html",
        categories=categories,
        places=places,
        kinds=KIND_OPTIONS,
    )


@app.post("/categories")
async def add_category(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    name: str = Form(...),
    kind: str = Form(...),
):
    category_kind = parse_kind(kind)
    if category_kind is None:
        raise ValidationError("Некорректный тип категории")

    category = await create_category(db, target_user.id, name, category_kind)
    flash(request, f"Категория «{category.name}» создана", "success")
    return RedirectResponse("/categories", status_code=303)


@app.post("/categories/{category_id}/delete")
async def remove_category(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    category_id: int,
):
    await delete_category(db, category_id, target_user.id)
    flash(request, "Категория удалена", "success")
    return RedirectResponse("/categories", status_code=303)


@app.post("/places")
async def add_place(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    name: str = Form(...),
):
    place = await create_spending_place(db, target_user.id, name)
    flash(request, f"Место «{place.name}» добавлено", "success")
    return RedirectResponse("/categories", status_code=303)


@app.post("/places/{place_id}/delete")
async def remove_place(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    place_id: int,
):
    await delete_spending_place(db, place_id, target_user.id)
    flash(request, "Место удалено", "success")
    return RedirectResponse("/categories", status_code=303)


# --- Reports ---


@app.get("/reports", response_class=HTMLResponse)
async def reports_page(
    request: Request,
    db: DbSession,
    current_user: CurrentUser,
    target_user: TargetUser,
    account_id: int | None = None,
    kind: str = "",
    date_from: str = "",
    date_to: str = "",
):
    accounts = await list_accounts(db, target_user.id)
    if account_id is None and accounts:
        account_id = accounts[0].id

    selected_account = next(
        (account for account in accounts if account.id == account_id),
        None,
    )
    selected_kind = parse_kind(kind)

    totals = []
    if selected_account is not None:
        totals = await get_totals_by_category(
            db,
            target_user.id,
            account_id=selected_account.id,
            kind=selected_kind,
            date_from=parse_date(date_from),
            date_to=parse_date(date_to, end_of_day=True),
        )

    return render(
        request,
        "reports.html",
        accounts=accounts,
        selected_account=selected_account,
        selected_account_id=account_id,
        totals=totals,
        kinds=KIND_OPTIONS,
        filters={
            "kind": selected_kind.value if selected_kind else "",
            "date_from": date_from,
            "date_to": date_to,
        },
    )


# --- Admin: user management & cross-user inspection ---


@app.get("/users", response_class=HTMLResponse)
async def users_page(
    request: Request,
    db: DbSession,
    admin_user: AdminUser,
    target_user: TargetUser,
):
    users = await list_users(db)
    return render(
        request,
        "users.html",
        users=users,
        roles=ROLE_OPTIONS,
    )


@app.post("/users")
async def admin_create_user(
    request: Request,
    db: DbSession,
    admin_user: AdminUser,
    username: str = Form(...),
    password: str = Form(...),
    role: str = Form(Role.USER.value),
):
    selected_role = parse_role(role)
    if selected_role is None:
        raise ValidationError("Некорректная роль")

    user = await create_user(db, username, password, role=selected_role)
    flash(request, f"Пользователь «{user.username}» создан", "success")
    return RedirectResponse("/users", status_code=303)


@app.get("/users/{user_id}/edit", response_class=HTMLResponse)
async def admin_edit_user_page(
    request: Request,
    db: DbSession,
    admin_user: AdminUser,
    target_user: TargetUser,
    user_id: int,
):
    edited_user = await get_user(db, user_id)
    return render(
        request,
        "user_edit.html",
        edited_user=edited_user,
        roles=ROLE_OPTIONS,
    )


@app.post("/users/{user_id}/edit")
async def admin_edit_user(
    request: Request,
    db: DbSession,
    admin_user: AdminUser,
    user_id: int,
    username: str = Form(...),
    role: str = Form(...),
    password: str = Form(""),
):
    selected_role = parse_role(role)
    if selected_role is None:
        raise ValidationError("Некорректная роль")

    updated = await update_user(
        db,
        user_id,
        username=username,
        password=password or None,
        role=selected_role,
    )
    flash(request, f"Пользователь «{updated.username}» обновлён", "success")
    return RedirectResponse("/users", status_code=303)


@app.post("/users/{user_id}/delete")
async def admin_delete_user(
    request: Request,
    db: DbSession,
    admin_user: AdminUser,
    user_id: int,
):
    await delete_user(db, user_id, actor_user_id=admin_user.id)
    if request.session.get("target_user_id") == user_id:
        request.session.pop("target_user_id", None)
    flash(request, "Пользователь удалён", "success")
    return RedirectResponse("/users", status_code=303)


@app.post("/users/{user_id}/manage")
async def admin_manage_user(
    request: Request,
    db: DbSession,
    admin_user: AdminUser,
    user_id: int,
):
    target = await get_user(db, user_id)
    if target.id == admin_user.id:
        request.session.pop("target_user_id", None)
        flash(request, "Вы вернулись к своим данным", "info")
    else:
        request.session["target_user_id"] = target.id
        flash(
            request,
            f"Открыты счета и операции пользователя «{target.username}»",
            "info",
        )
    return RedirectResponse("/dashboard", status_code=303)


@app.post("/users/stop-managing")
async def admin_stop_managing(
    request: Request,
    admin_user: AdminUser,
):
    request.session.pop("target_user_id", None)
    flash(request, "Вы вернулись к своим данным", "info")
    return RedirectResponse("/users", status_code=303)
