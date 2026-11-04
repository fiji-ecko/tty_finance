from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.widgets import Footer, Header, Static

from db import list_currencies, list_users, seed_currencies, session_scope


class FinanceApp(App):
    """Entry point for the terminal finance application."""

    TITLE = "tty_finance"
    SUB_TITLE = "Personal finance in the terminal"

    CSS = """
    #body {
        align: center middle;
        height: 1fr;
    }

    #status {
        width: 72;
        height: auto;
        padding: 1 2;
        border: round $accent;
        background: $surface;
    }
    """

    BINDINGS = [
        ("r", "refresh_status", "Refresh"),
        ("q", "quit", "Quit"),
    ]

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="body"):
            yield Static("Connecting to the database...", id="status")
        yield Footer()

    async def on_mount(self) -> None:
        await self.refresh_status()

    async def refresh_status(self) -> None:
        """Check the database and show the current bootstrap state."""
        status = self.query_one("#status", Static)
        status.update("Connecting to the database...")

        try:
            async with session_scope() as session:
                await seed_currencies(session)
                users = await list_users(session)
                currencies = await list_currencies(session)
        except Exception:
            self.log.exception("Database bootstrap failed")
            status.update(
                "[b red]Database connection failed[/b red]\n\n"
                "Check DATABASE_URL and make sure PostgreSQL is running.\n\n"
                "[dim]r - retry   q - quit[/dim]",
            )
            return

        codes = ", ".join(currency.code for currency in currencies)
        users_hint = (
            "No users yet. Registration and login screens are the next step."
            if not users
            else f"{len(users)} user(s) found."
        )

        status.update(
            "\n".join(
                [
                    "[b]tty_finance[/b]",
                    "",
                    "[green]Database: connected[/green]",
                    f"Currencies: {codes or 'none'}",
                    f"Users: {len(users)}",
                    "",
                    users_hint,
                    "",
                    "[dim]r - refresh   q - quit[/dim]",
                ],
            ),
        )

    async def action_refresh_status(self) -> None:
        await self.refresh_status()
