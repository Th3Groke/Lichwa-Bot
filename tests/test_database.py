"""Unit tests for bot.database."""

from datetime import date
from pathlib import Path

import pytest

from bot.calculator import DEFAULT_RATES, calculate_loan
from bot.database import Database


@pytest.fixture
async def db(tmp_path: Path):
    database = Database(str(tmp_path / "test_lichwa.db"))
    await database.connect()
    try:
        yield database
    finally:
        await database.close()


async def test_initial_seeding(db: Database) -> None:
    rates = await db.get_interest_rates()
    assert rates == DEFAULT_RATES
    assert await db.get_setting("payday_day") == "10"
    assert await db.get_setting("penalty_rate") == "15.0"
    assert await db.get_setting("grace_days") == "7"
    assert await db.get_setting("requests_enabled") == "1"


async def test_create_loan_and_fifo_repayments(db: Database) -> None:
    c1 = calculate_loan(100.0, 15.0)  # total 115.00
    loan1 = await db.create_loan(
        borrower_id="111",
        lender_id="222",
        principal=c1.principal,
        days_since_payday=1,
        interest_rate=c1.interest_rate,
        interest_amount=c1.interest_amount,
        due_date=date(2026, 6, 17),
        description="obiad",
    )
    c2 = calculate_loan(200.0, 10.0)  # total 220.00
    loan2 = await db.create_loan(
        borrower_id="111",
        lender_id="222",
        principal=c2.principal,
        days_since_payday=5,
        interest_rate=c2.interest_rate,
        interest_amount=c2.interest_amount,
        due_date=date(2026, 6, 17),
        description="paliwo",
    )

    summary = await db.get_debt_summary()
    assert summary.active_count == 2
    assert summary.total_principal == 300.00
    assert summary.total_interest == 35.00
    assert summary.total_remaining == 335.00

    # Pay 150 FIFO: fully pays loan1 (115.00) and puts 35.00 towards loan2
    applied, leftover = await db.record_repayment(amount=150.0, actor_id="222")
    assert leftover == 0.0
    assert len(applied) == 2
    assert applied[0][0].id == loan1.id
    assert applied[0][0].status == "PAID"
    assert applied[0][1] == 115.00
    assert applied[1][0].id == loan2.id
    assert applied[1][0].status == "ACTIVE"
    assert applied[1][0].remaining == 185.00

    summary2 = await db.get_debt_summary()
    assert summary2.active_count == 1
    assert summary2.total_remaining == 185.00


async def test_overdue_penalty_and_extension(db: Database) -> None:
    c = calculate_loan(100.0, 10.0)  # total 110.00
    loan = await db.create_loan(
        borrower_id="111",
        lender_id="222",
        principal=c.principal,
        days_since_payday=5,
        interest_rate=c.interest_rate,
        interest_amount=c.interest_amount,
        due_date=date(2026, 6, 17),
    )

    # Not overdue on due date
    assert await db.get_overdue_loans(date(2026, 6, 17)) == []
    # Overdue the next day
    overdue = await db.get_overdue_loans(date(2026, 6, 18))
    assert [l.id for l in overdue] == [loan.id]

    # Grant extension until June 25 -> no longer overdue on June 18
    await db.grant_extension(
        loan_id=loan.id,
        extension_until=date(2026, 6, 25),
        actor_id="222",
        reason="uzgodniono",
    )
    assert await db.get_overdue_loans(date(2026, 6, 18)) == []
    assert [l.id for l in await db.get_overdue_loans(date(2026, 6, 26))] == [loan.id]

    # Apply 15% penalty on principal (15.00) -> total due becomes 125.00
    updated, pen = await db.apply_penalty(loan_id=loan.id, penalty_percent=15.0, actor_id="222")
    assert pen == 15.00
    assert updated.penalty_amount == 15.00
    assert updated.total_due == 125.00
    assert updated.penalty_applied == 1
    # Unpenalized filter excludes it now
    assert await db.get_overdue_loans(date(2026, 6, 26), unpenalized_only=True) == []


async def test_rate_customization_and_cancel(db: Database) -> None:
    await db.set_interest_rate(1, 20.0)
    rates = await db.get_interest_rates()
    assert rates[1] == 20.0

    await db.reset_interest_rates()
    rates_reset = await db.get_interest_rates()
    assert rates_reset == DEFAULT_RATES

    c = calculate_loan(50.0, 15.0)
    loan = await db.create_loan(
        borrower_id="111",
        lender_id="222",
        principal=c.principal,
        days_since_payday=1,
        interest_rate=c.interest_rate,
        interest_amount=c.interest_amount,
        due_date=date(2026, 6, 17),
    )
    cancelled = await db.cancel_loan(loan_id=loan.id, actor_id="222")
    assert cancelled.status == "CANCELLED"
    summary = await db.get_debt_summary()
    assert summary.active_count == 0
    assert summary.total_remaining == 0.0


async def test_records_peak_debt_and_csv_export(db: Database) -> None:
    # Empty records
    empty = await db.get_records()
    assert empty.total_loans_count == 0
    assert empty.biggest_single_loan is None
    assert empty.peak_debt == 0.0

    # Loan 1: 100 @ 15% = 115.00
    c1 = calculate_loan(100.0, 15.0)
    loan1 = await db.create_loan(
        borrower_id="111",
        lender_id="222",
        principal=c1.principal,
        days_since_payday=1,
        interest_rate=c1.interest_rate,
        interest_amount=c1.interest_amount,
        due_date=date(2026, 6, 17),
        description="pizza",
    )
    is_peak1, peak1 = await db.update_peak_debt("2026-06-01")
    assert is_peak1 is True
    assert peak1 == 115.00

    # Loan 2: 300 @ 5% = 315.00 -> total active debt 430.00
    c2 = calculate_loan(300.0, 5.0)
    loan2 = await db.create_loan(
        borrower_id="111",
        lender_id="222",
        principal=c2.principal,
        days_since_payday=12,
        interest_rate=c2.interest_rate,
        interest_amount=c2.interest_amount,
        due_date=date(2026, 6, 17),
        description="rower",
    )
    is_peak2, peak2 = await db.update_peak_debt("2026-06-05")
    assert is_peak2 is True
    assert peak2 == 430.00

    # Repay loan1 fully -> active debt drops to 315.00, but peak_debt stays 430.00
    await db.record_repayment(amount=115.0, actor_id="222", loan_id=loan1.id)
    is_peak3, peak3 = await db.update_peak_debt("2026-06-10")
    assert is_peak3 is False
    assert peak3 == 430.00

    records = await db.get_records()
    assert records.total_loans_count == 2
    assert records.active_loans_count == 1
    assert records.paid_loans_count == 1
    assert records.total_borrowed == 400.00
    assert records.average_loan == 200.00
    assert records.total_interest_charged == 30.00
    assert records.total_repaid == 115.00
    assert records.biggest_single_loan is not None
    assert records.biggest_single_loan.id == loan2.id
    assert records.highest_rate_loan is not None
    assert records.highest_rate_loan.id == loan1.id
    assert records.peak_debt == 430.00
    assert records.peak_debt_date == "2026-06-05"

    # CSV exports
    loans_csv = await db.export_loans_csv()
    assert loans_csv.startswith("\ufeffID,Status,")
    assert "pizza" in loans_csv
    assert "rower" in loans_csv

    tx_csv = await db.export_transactions_csv()
    assert tx_csv.startswith("\ufeffID,ID pozyczki,Typ,Kwota,Data,Notatka")
    assert "REPAYMENT" in tx_csv
