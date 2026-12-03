from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated

from sqlalchemy import (
    CheckConstraint, DateTime, Enum as SQLEnum, ForeignKey, Index, 
    Integer, MetaData, Numeric, String, UniqueConstraint, func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Kind(str, Enum):
    INCOME = "income"
    EXPENSE = "expense"


class Role(str, Enum):
    ADMIN = "admin"
    USER = "user"


def _enum_values(enum_cls: type[Enum]) -> list[str]:
    return [member.value for member in enum_cls]


NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


pk_an = Annotated[int, mapped_column(primary_key=True)]
name_an = Annotated[str, mapped_column(String(55))]
money_an = Annotated[Decimal, mapped_column(Numeric(18, 4))]
created_at_an = Annotated[
    datetime,
    mapped_column(DateTime(timezone=True), server_default=func.now()),
]
updated_at_an = Annotated[
    datetime,
    mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    ),
]


class User(Base):
    __tablename__ = "users"

    id: Mapped[pk_an]
    username: Mapped[str] = mapped_column(String(55), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(
        SQLEnum(Role, name="role", values_callable=_enum_values),
        default=Role.USER,
        server_default=Role.USER.value,
    )
    created_at: Mapped[created_at_an]

    accounts: Mapped[list["Account"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    categories: Mapped[list["Category"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    spending_places: Mapped[list["SpendingPlace"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Currency(Base):
    __tablename__ = "currencies"

    id: Mapped[pk_an]
    code: Mapped[str] = mapped_column(String(3), unique=True)
    name: Mapped[str] = mapped_column(String(55))
    symbol: Mapped[str] = mapped_column(String(8))
    fraction_digits: Mapped[int] = mapped_column(
        Integer,
        default=2,
        server_default="2",
    )

    accounts: Mapped[list["Account"]] = relationship(back_populates="currency")

    __table_args__ = (
        CheckConstraint(
            "code = UPPER(code) AND LENGTH(code) = 3",
            name="code_iso_format",
        ),
        CheckConstraint(
            "fraction_digits BETWEEN 0 AND 4",
            name="fraction_digits_range",
        ),
    )


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[pk_an]
    name: Mapped[name_an]
    created_at: Mapped[created_at_an]

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
    )
    currency_id: Mapped[int] = mapped_column(
        ForeignKey("currencies.id", ondelete="RESTRICT"),
        index=True,
    )

    user: Mapped["User"] = relationship(back_populates="accounts")
    currency: Mapped["Currency"] = relationship(back_populates="accounts")
    transactions: Mapped[list["Transaction"]] = relationship(
        back_populates="account",
        passive_deletes=True,
    )

    __table_args__ = (UniqueConstraint("user_id", "name"),)


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[pk_an]
    name: Mapped[name_an]
    kind: Mapped[Kind] = mapped_column(
        SQLEnum(Kind, name="kind", values_callable=_enum_values),
        default=Kind.EXPENSE,
        server_default=Kind.EXPENSE.value,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
    )

    user: Mapped["User"] = relationship(back_populates="categories")
    transactions: Mapped[list["Transaction"]] = relationship(
        back_populates="category",
        passive_deletes=True,
    )

    __table_args__ = (UniqueConstraint("user_id", "kind", "name"),)


class SpendingPlace(Base):
    __tablename__ = "spending_places"

    id: Mapped[pk_an]
    name: Mapped[name_an]

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
    )

    user: Mapped["User"] = relationship(back_populates="spending_places")
    transactions: Mapped[list["Transaction"]] = relationship(
        back_populates="spending_place",
        passive_deletes=True,
    )

    __table_args__ = (UniqueConstraint("user_id", "name"),)


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[pk_an]
    name: Mapped[str] = mapped_column(String(255))
    amount: Mapped[money_an]
    kind: Mapped[Kind] = mapped_column(
        SQLEnum(Kind, name="kind", values_callable=_enum_values),
    )
    created_at: Mapped[created_at_an]
    updated_at: Mapped[updated_at_an]

    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="RESTRICT"),
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"),
        index=True,
    )
    spending_place_id: Mapped[int | None] = mapped_column(
        ForeignKey("spending_places.id", ondelete="SET NULL"),
        index=True,
    )

    account: Mapped["Account"] = relationship(back_populates="transactions")
    category: Mapped["Category"] = relationship(back_populates="transactions")
    spending_place: Mapped["SpendingPlace | None"] = relationship(
        back_populates="transactions",
    )

    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        Index(
            "ix_transactions_account_id_created_at",
            "account_id",
            "created_at",
        ),
        Index("ix_transactions_created_at", "created_at"),
    )
