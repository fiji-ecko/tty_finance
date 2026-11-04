**tty_finance** - это терминальное приложение для подсчета финансов.

Какие характеристики:
- Добавление/удаление затрат/прибыли
- Создание отдельных счетов
- Создание несколько пользователей

Библиотеки: textual, sqlalchemy
База данных: PostgreSQL

## Запуск

```bash
./scripts/run.sh python main.py
```

При старте приложение проверяет подключение к БД и создаёт базовые валюты.
Управление: `r` — обновить статус, `q` — выход.

## Миграции

Схема БД управляется через Alembic. URL подключения берётся из переменной
окружения `DATABASE_URL`, а если она не задана — из `alembic.ini`
(по умолчанию `postgresql+asyncpg:///tty_finance`).

```bash
./scripts/run.sh alembic upgrade head
./scripts/run.sh alembic revision --autogenerate -m "описание изменения"
./scripts/run.sh alembic downgrade -1
```

## Тесты

```bash
./scripts/run.sh pytest
```

Тесты берут URL из `TEST_DATABASE_URL`, а по умолчанию используют
`tty_finance_test`. База должна существовать; схема создаётся автоматически
при первом запуске. Каждый тест выполняется в отдельной транзакции и
откатывает изменения.

`scripts/run.sh` — обёртка над `uv run`. На NixOS она сама добавляет
`libstdc++` в `LD_LIBRARY_PATH`, который нужен `asyncpg` и `greenlet`.
