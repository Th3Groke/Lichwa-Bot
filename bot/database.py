"""Async SQLite persistence layer for LichwaBot."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import aiosqlite

from bot.calculator import DEFAULT_RATES, calculate_penalty, round_money

DEFAULT_SETTINGS: dict[str, str] = {
    "payday_day": "10",
    "penalty_rate": "15.0",
    "grace_days": "7",
    "auto_penalty": "0",
    "currency": "zł",
    "channel_id": "",
    "dashboard_message_id": "",
    "lender_id": "",
    "borrower_id": "",
    "last_payday_reminder": "",
    "last_warning_reminder": "",
}


@dataclass
class Loan:
    id: int
    borrower_id: str | None
    lender_id: str | None
    principal: float
    days_since_payday: int
    interest_rate: float
    interest_amount: float
    penalty_amount: float
    amount_paid: float
    description: str
    status: str  # ACTIVE, PAID, CANCELLED
    created_at: str
    due_date: str
    extension_until: str | None
    penalty_applied: int

    @property
    def total_due(self) -> float:
        return round_money(
            Decimal(str(self.principal))
            + Decimal(str(self.interest_amount))
            + Decimal(str(self.penalty_amount))
        )

    @property
    def remaining(self) -> float:
        rem = Decimal(str(self.total_due)) - Decimal(str(self.amount_paid))
        return max(0.0, round_money(rem))


@dataclass
class Transaction:
    id: int
    loan_id: int | None
    type: str  # LOAN, REPAYMENT, PENALTY, EXTENSION, CANCEL
    amount: float
    note: str
    created_by: str | None
    created_at: str


@dataclass
class DebtSummary:
    active_count: int
    total_principal: float
    total_interest: float
    total_penalties: float
    total_paid: float
    total_remaining: float


class Database:
    """Async SQLite database manager."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        parent = os.path.dirname(os.path.abspath(self.db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA foreign_keys = ON")
        await self._init_schema()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected")
        return self._conn

    async def _init_schema(self) -> None:
        await self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS interest_rates (
                day INTEGER PRIMARY KEY,
                rate REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS loans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                borrower_id TEXT,
                lender_id TEXT,
                principal REAL NOT NULL,
                days_since_payday INTEGER NOT NULL,
                interest_rate REAL NOT NULL,
                interest_amount REAL NOT NULL,
                penalty_amount REAL NOT NULL DEFAULT 0.0,
                amount_paid REAL NOT NULL DEFAULT 0.0,
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                created_at TEXT NOT NULL,
                due_date TEXT NOT NULL,
                extension_until TEXT,
                penalty_applied INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loan_id INTEGER,
                type TEXT NOT NULL,
                amount REAL NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_by TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (loan_id) REFERENCES loans(id)
            );
            """
        )

        for key, value in DEFAULT_SETTINGS.items():
            await self.conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )

        cursor = await self.conn.execute("SELECT COUNT(*) FROM interest_rates")
        row = await cursor.fetchone()
        if row is not None and row[0] == 0:
            await self.conn.executemany(
                "INSERT INTO interest_rates (day, rate) VALUES (?, ?)",
                list(DEFAULT_RATES.items()),
            )

        await self.conn.commit()

    async def seed_env_defaults(
        self,
        lender_id: int | None = None,
        borrower_id: int | None = None,
        channel_id: int | None = None,
    ) -> None:
        """Populate empty settings from environment variables on first startup."""
        if lender_id and not await self.get_setting("lender_id"):
            await self.set_setting("lender_id", str(lender_id))
        if borrower_id and not await self.get_setting("borrower_id"):
            await self.set_setting("borrower_id", str(borrower_id))
        if channel_id and not await self.get_setting("channel_id"):
            await self.set_setting("channel_id", str(channel_id))

    # --- Settings ---

    async def get_setting(self, key: str, default: str = "") -> str:
        cursor = await self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        )
        row = await cursor.fetchone()
        return row["value"] if row is not None else default

    async def set_setting(self, key: str, value: str) -> None:
        await self.conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await self.conn.commit()

    async def get_all_settings(self) -> dict[str, str]:
        cursor = await self.conn.execute("SELECT key, value FROM settings")
        rows = await cursor.fetchall()
        return {row["key"]: row["value"] for row in rows}

    # --- Interest Rates ---

    async def get_interest_rates(self) -> dict[int, float]:
        cursor = await self.conn.execute(
            "SELECT day, rate FROM interest_rates ORDER BY day ASC"
        )
        rows = await cursor.fetchall()
        return {int(row["day"]): float(row["rate"]) for row in rows}

    async def set_interest_rate(self, day: int, rate: float) -> None:
        await self.conn.execute(
            "INSERT INTO interest_rates (day, rate) VALUES (?, ?) "
            "ON CONFLICT(day) DO UPDATE SET rate = excluded.rate",
            (day, round_money(rate)),
        )
        await self.conn.commit()

    async def replace_interest_rates(self, rates: dict[int, float]) -> None:
        await self.conn.execute("DELETE FROM interest_rates")
        await self.conn.executemany(
            "INSERT INTO interest_rates (day, rate) VALUES (?, ?)",
            [(d, round_money(r)) for d, r in sorted(rates.items())],
        )
        await self.conn.commit()

    async def reset_interest_rates(self) -> None:
        await self.replace_interest_rates(DEFAULT_RATES)

    # --- Loans ---

    @staticmethod
    def _row_to_loan(row: aiosqlite.Row) -> Loan:
        return Loan(
            id=int(row["id"]),
            borrower_id=row["borrower_id"],
            lender_id=row["lender_id"],
            principal=float(row["principal"]),
            days_since_payday=int(row["days_since_payday"]),
            interest_rate=float(row["interest_rate"]),
            interest_amount=float(row["interest_amount"]),
            penalty_amount=float(row["penalty_amount"]),
            amount_paid=float(row["amount_paid"]),
            description=str(row["description"]),
            status=str(row["status"]),
            created_at=str(row["created_at"]),
            due_date=str(row["due_date"]),
            extension_until=row["extension_until"],
            penalty_applied=int(row["penalty_applied"]),
        )

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    async def create_loan(
        self,
        *,
        borrower_id: str | None,
        lender_id: str | None,
        principal: float,
        days_since_payday: int,
        interest_rate: float,
        interest_amount: float,
        due_date: date,
        description: str = "",
        created_at: str | None = None,
    ) -> Loan:
        now = created_at or self._now_iso()
        cursor = await self.conn.execute(
            """
            INSERT INTO loans (
                borrower_id, lender_id, principal, days_since_payday,
                interest_rate, interest_amount, penalty_amount, amount_paid,
                description, status, created_at, due_date, extension_until, penalty_applied
            ) VALUES (?, ?, ?, ?, ?, ?, 0.0, 0.0, ?, 'ACTIVE', ?, ?, NULL, 0)
            """,
            (
                borrower_id,
                lender_id,
                round_money(principal),
                days_since_payday,
                round_money(interest_rate),
                round_money(interest_amount),
                description.strip(),
                now,
                due_date.isoformat(),
            ),
        )
        loan_id = int(cursor.lastrowid)
        await self.conn.execute(
            """
            INSERT INTO transactions (loan_id, type, amount, note, created_by, created_at)
            VALUES (?, 'LOAN', ?, ?, ?, ?)
            """,
            (loan_id, round_money(principal), description.strip(), lender_id, now),
        )
        await self.conn.commit()
        loan = await self.get_loan(loan_id)
        assert loan is not None
        return loan

    async def get_loan(self, loan_id: int) -> Loan | None:
        cursor = await self.conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,))
        row = await cursor.fetchone()
        return self._row_to_loan(row) if row is not None else None

    async def list_loans(
        self,
        *,
        status: str | None = None,
        borrower_id: str | None = None,
        limit: int = 50,
        oldest_first: bool = False,
    ) -> list[Loan]:
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if borrower_id is not None:
            clauses.append("borrower_id = ?")
            params.append(borrower_id)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order = "ASC" if oldest_first else "DESC"
        params.append(limit)
        cursor = await self.conn.execute(
            f"SELECT * FROM loans {where} ORDER BY id {order} LIMIT ?",
            params,
        )
        rows = await cursor.fetchall()
        return [self._row_to_loan(r) for r in rows]

    async def get_debt_summary(self, borrower_id: str | None = None) -> DebtSummary:
        loans = await self.list_loans(status="ACTIVE", borrower_id=borrower_id, limit=1000)
        total_principal = Decimal("0.00")
        total_interest = Decimal("0.00")
        total_penalties = Decimal("0.00")
        total_paid = Decimal("0.00")
        total_remaining = Decimal("0.00")

        for loan in loans:
            total_principal += Decimal(str(loan.principal))
            total_interest += Decimal(str(loan.interest_amount))
            total_penalties += Decimal(str(loan.penalty_amount))
            total_paid += Decimal(str(loan.amount_paid))
            total_remaining += Decimal(str(loan.remaining))

        return DebtSummary(
            active_count=len(loans),
            total_principal=round_money(total_principal),
            total_interest=round_money(total_interest),
            total_penalties=round_money(total_penalties),
            total_paid=round_money(total_paid),
            total_remaining=round_money(total_remaining),
        )

    async def record_repayment(
        self,
        *,
        amount: float,
        actor_id: str | None,
        loan_id: int | None = None,
        borrower_id: str | None = None,
        note: str = "",
    ) -> tuple[list[tuple[Loan, float]], float]:
        """Apply a repayment to a specific loan or FIFO across active loans.

        Returns (list of (updated_loan, applied_amount), leftover_overpayment).
        """
        if amount <= 0:
            raise ValueError("Repayment amount must be > 0")

        if loan_id is not None:
            target = await self.get_loan(loan_id)
            if target is None or target.status != "ACTIVE":
                raise ValueError(f"Aktywna pożyczka #{loan_id} nie istnieje.")
            targets = [target]
        else:
            targets = await self.list_loans(
                status="ACTIVE",
                borrower_id=borrower_id,
                limit=1000,
                oldest_first=True,
            )
            if not targets:
                raise ValueError("Brak aktywnych pożyczek do spłaty.")

        remaining_payment = Decimal(str(round_money(amount)))
        now = self._now_iso()
        applied: list[tuple[Loan, float]] = []

        for loan in targets:
            if remaining_payment <= Decimal("0.00"):
                break
            loan_rem = Decimal(str(loan.remaining))
            if loan_rem <= Decimal("0.00"):
                continue

            pay_here = min(remaining_payment, loan_rem)
            new_paid = Decimal(str(loan.amount_paid)) + pay_here
            new_status = "PAID" if new_paid >= Decimal(str(loan.total_due)) else "ACTIVE"

            await self.conn.execute(
                "UPDATE loans SET amount_paid = ?, status = ? WHERE id = ?",
                (round_money(new_paid), new_status, loan.id),
            )
            await self.conn.execute(
                """
                INSERT INTO transactions (loan_id, type, amount, note, created_by, created_at)
                VALUES (?, 'REPAYMENT', ?, ?, ?, ?)
                """,
                (loan.id, round_money(pay_here), note.strip(), actor_id, now),
            )
            remaining_payment -= pay_here
            updated = await self.get_loan(loan.id)
            assert updated is not None
            applied.append((updated, round_money(pay_here)))

        await self.conn.commit()
        return applied, round_money(remaining_payment)

    async def apply_penalty(
        self,
        *,
        loan_id: int,
        penalty_percent: float,
        actor_id: str | None,
        note: str = "",
    ) -> tuple[Loan, float]:
        loan = await self.get_loan(loan_id)
        if loan is None or loan.status != "ACTIVE":
            raise ValueError(f"Aktywna pożyczka #{loan_id} nie istnieje.")

        penalty_val = calculate_penalty(loan.principal, penalty_percent)
        new_penalty_total = round_money(
            Decimal(str(loan.penalty_amount)) + Decimal(str(penalty_val))
        )
        now = self._now_iso()

        await self.conn.execute(
            "UPDATE loans SET penalty_amount = ?, penalty_applied = penalty_applied + 1 WHERE id = ?",
            (new_penalty_total, loan_id),
        )
        await self.conn.execute(
            """
            INSERT INTO transactions (loan_id, type, amount, note, created_by, created_at)
            VALUES (?, 'PENALTY', ?, ?, ?, ?)
            """,
            (
                loan_id,
                penalty_val,
                note.strip() or f"Kara {penalty_percent:.2f}% podstawy oprocentowania",
                actor_id,
                now,
            ),
        )
        await self.conn.commit()
        updated = await self.get_loan(loan_id)
        assert updated is not None
        return updated, penalty_val

    async def grant_extension(
        self,
        *,
        loan_id: int,
        extension_until: date,
        actor_id: str | None,
        reason: str = "",
    ) -> Loan:
        loan = await self.get_loan(loan_id)
        if loan is None or loan.status != "ACTIVE":
            raise ValueError(f"Aktywna pożyczka #{loan_id} nie istnieje.")

        now = self._now_iso()
        await self.conn.execute(
            "UPDATE loans SET extension_until = ? WHERE id = ?",
            (extension_until.isoformat(), loan_id),
        )
        await self.conn.execute(
            """
            INSERT INTO transactions (loan_id, type, amount, note, created_by, created_at)
            VALUES (?, 'EXTENSION', 0.0, ?, ?, ?)
            """,
            (
                loan_id,
                f"Odroczenie do {extension_until.isoformat()}"
                + (f": {reason.strip()}" if reason.strip() else ""),
                actor_id,
                now,
            ),
        )
        await self.conn.commit()
        updated = await self.get_loan(loan_id)
        assert updated is not None
        return updated

    async def cancel_loan(self, *, loan_id: int, actor_id: str | None) -> Loan:
        loan = await self.get_loan(loan_id)
        if loan is None:
            raise ValueError(f"Pożyczka #{loan_id} nie istnieje.")
        if loan.status == "CANCELLED":
            raise ValueError(f"Pożyczka #{loan_id} jest już anulowana.")

        now = self._now_iso()
        await self.conn.execute(
            "UPDATE loans SET status = 'CANCELLED' WHERE id = ?",
            (loan_id,),
        )
        await self.conn.execute(
            """
            INSERT INTO transactions (loan_id, type, amount, note, created_by, created_at)
            VALUES (?, 'CANCEL', ?, 'Anulowano pożyczkę', ?, ?)
            """,
            (loan_id, loan.principal, actor_id, now),
        )
        await self.conn.commit()
        updated = await self.get_loan(loan_id)
        assert updated is not None
        return updated

    async def get_overdue_loans(self, today: date, unpenalized_only: bool = True) -> list[Loan]:
        """Return active loans whose due_date (and optional extension_until) has passed."""
        active = await self.list_loans(status="ACTIVE", limit=1000, oldest_first=True)
        overdue: list[Loan] = []
        for loan in active:
            if unpenalized_only and loan.penalty_applied > 0:
                continue
            effective_due = date.fromisoformat(loan.due_date)
            if loan.extension_until:
                ext_date = date.fromisoformat(loan.extension_until)
                if ext_date > effective_due:
                    effective_due = ext_date
            if today > effective_due:
                overdue.append(loan)
        return overdue

    async def list_transactions(self, limit: int = 20) -> list[Transaction]:
        cursor = await self.conn.execute(
            "SELECT * FROM transactions ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cursor.fetchall()
        return [
            Transaction(
                id=int(r["id"]),
                loan_id=int(r["loan_id"]) if r["loan_id"] is not None else None,
                type=str(r["type"]),
                amount=float(r["amount"]),
                note=str(r["note"]),
                created_by=r["created_by"],
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]
