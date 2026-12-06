"""Unit tests for bot.calculator."""

from datetime import date

import pytest

from bot.calculator import (
    DEFAULT_RATES,
    calculate_loan,
    calculate_penalty,
    days_since_payday,
    due_date_for_loan,
    generate_exponential_rates,
    last_payday_on_or_before,
    lookup_rate,
    next_payday_after,
)


def test_default_rates_match_image_exactly() -> None:
    expected = {
        1: 15.00, 2: 13.66, 3: 12.44, 4: 11.34, 5: 10.32,
        6: 9.40, 7: 8.57, 8: 7.80, 9: 7.11, 10: 6.47,
        11: 5.90, 12: 5.37, 13: 4.89, 14: 4.46, 15: 4.06,
        16: 3.70, 17: 3.37, 18: 3.07, 19: 2.79, 20: 2.54,
        21: 2.32, 22: 2.11, 23: 1.92, 24: 1.75, 25: 1.60,
        26: 1.45, 27: 1.32, 28: 1.21, 29: 1.10, 30: 1.00,
    }
    assert DEFAULT_RATES == expected


def test_exponential_curve_reproduces_default_table() -> None:
    generated = generate_exponential_rates(15.0, 1.0, days=30)
    assert generated[1] == 15.00
    assert generated[30] == 1.00
    for day in range(1, 31):
        assert abs(generated[day] - DEFAULT_RATES[day]) <= 0.01


def test_days_since_payday_cycle() -> None:
    # Payday on the 10th
    assert days_since_payday(date(2026, 5, 10), payday_day=10) == 1
    assert days_since_payday(date(2026, 5, 11), payday_day=10) == 2
    assert days_since_payday(date(2026, 5, 19), payday_day=10) == 10
    # Day before next payday after 30-day April -> Day 30
    assert days_since_payday(date(2026, 5, 9), payday_day=10) == 30
    # Day before next payday after 31-day May -> clamped to 30
    assert days_since_payday(date(2026, 6, 9), payday_day=10, max_day=30) == 30


def test_payday_year_boundary_and_february() -> None:
    assert last_payday_on_or_before(date(2026, 1, 5), payday_day=10) == date(2025, 12, 10)
    assert next_payday_after(date(2025, 12, 15), payday_day=10) == date(2026, 1, 10)
    # Clamping payday=31 in February
    assert last_payday_on_or_before(date(2026, 3, 1), payday_day=31) == date(2026, 2, 28)
    assert last_payday_on_or_before(date(2024, 3, 1), payday_day=31) == date(2024, 2, 29)


def test_due_date_for_loan() -> None:
    # Borrowed on May 10 (payday) -> next payday is June 10, +7 days = June 17
    assert due_date_for_loan(date(2026, 5, 10), payday_day=10, grace_days=7) == date(2026, 6, 17)
    # Borrowed on May 9 -> next payday is May 10, +7 days = May 17
    assert due_date_for_loan(date(2026, 5, 9), payday_day=10, grace_days=7) == date(2026, 5, 17)


def test_calculate_loan_and_penalty_precision() -> None:
    # 100 * 13.66% = 13.66 -> rounded up to 14.00 -> total 114.00
    calc = calculate_loan(100.0, 13.66)
    assert calc.principal == 100.00
    assert calc.interest_amount == 14.00
    assert calc.total_due == 114.00

    # Exact whole zloty stays exact (100 * 15% = 15.00 -> 115.00)
    calc_exact = calculate_loan(100.0, 15.0)
    assert calc_exact.interest_amount == 15.00
    assert calc_exact.total_due == 115.00

    # 33.33 * 15% = 4.9995 -> exact total 38.3295 -> rounded up to 39.00
    calc2 = calculate_loan(33.33, 15.0)
    assert calc2.total_due == 39.00
    assert calc2.interest_amount == 5.67

    # Penalties rounded up to full zloty
    assert calculate_penalty(200.0, 15.0) == 30.00
    assert calculate_penalty(133.33, 15.0) == 20.00
    assert calculate_penalty(101.0, 15.0) == 16.00


def test_lookup_rate_clamping() -> None:
    assert lookup_rate(DEFAULT_RATES, 0) == 15.00
    assert lookup_rate(DEFAULT_RATES, 31) == 1.00
    assert lookup_rate(DEFAULT_RATES, 15) == 4.06


def test_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        calculate_loan(0, 10.0)
    with pytest.raises(ValueError):
        calculate_loan(100, -1.0)
    with pytest.raises(ValueError):
        generate_exponential_rates(0, 1.0, 30)
