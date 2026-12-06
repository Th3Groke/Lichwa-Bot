"""Pure calculation logic for interest rates, payday cycles, and penalties."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

# Exact values from oprocentowanie.png ("Tabela opłat dla Bartka")
DEFAULT_RATES: dict[int, float] = {
    1: 15.00,
    2: 13.66,
    3: 12.44,
    4: 11.34,
    5: 10.32,
    6: 9.40,
    7: 8.57,
    8: 7.80,
    9: 7.11,
    10: 6.47,
    11: 5.90,
    12: 5.37,
    13: 4.89,
    14: 4.46,
    15: 4.06,
    16: 3.70,
    17: 3.37,
    18: 3.07,
    19: 2.79,
    20: 2.54,
    21: 2.32,
    22: 2.11,
    23: 1.92,
    24: 1.75,
    25: 1.60,
    26: 1.45,
    27: 1.32,
    28: 1.21,
    29: 1.10,
    30: 1.00,
}

TWO_PLACES = Decimal("0.01")
WHOLE_UNIT = Decimal("1")


def round_money(value: float | Decimal) -> float:
    """Round a monetary or percentage amount to 2 decimal places (HALF_UP)."""
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    return float(dec.quantize(TWO_PLACES, rounding=ROUND_HALF_UP))


def generate_exponential_rates(
    max_rate: float,
    min_rate: float,
    days: int = 30,
) -> dict[int, float]:
    """Generate an exponentially decaying rate schedule from day 1 (max_rate) to day N (min_rate)."""
    if days < 1:
        raise ValueError("days must be >= 1")
    if max_rate <= 0 or min_rate <= 0:
        raise ValueError("max_rate and min_rate must be > 0")
    if days == 1:
        return {1: round_money(max_rate)}

    rates: dict[int, float] = {}
    ratio = min_rate / max_rate
    for day in range(1, days + 1):
        exponent = (day - 1) / (days - 1)
        val = max_rate * (ratio ** exponent)
        rates[day] = round_money(val)
    return rates


def _safe_day_in_month(year: int, month: int, day: int) -> date:
    last_dom = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last_dom))


def last_payday_on_or_before(target_date: date, payday_day: int) -> date:
    """Return the most recent payday on or before target_date."""
    if not 1 <= payday_day <= 31:
        raise ValueError("payday_day must be between 1 and 31")

    this_month_payday = _safe_day_in_month(target_date.year, target_date.month, payday_day)
    if target_date >= this_month_payday:
        return this_month_payday

    if target_date.month == 1:
        prev_year, prev_month = target_date.year - 1, 12
    else:
        prev_year, prev_month = target_date.year, target_date.month - 1
    return _safe_day_in_month(prev_year, prev_month, payday_day)


def next_payday_after(target_date: date, payday_day: int) -> date:
    """Return the next payday strictly after target_date."""
    if not 1 <= payday_day <= 31:
        raise ValueError("payday_day must be between 1 and 31")

    this_month_payday = _safe_day_in_month(target_date.year, target_date.month, payday_day)
    if target_date < this_month_payday:
        return this_month_payday

    if target_date.month == 12:
        next_year, next_month = target_date.year + 1, 1
    else:
        next_year, next_month = target_date.year, target_date.month + 1
    return _safe_day_in_month(next_year, next_month, payday_day)


def days_since_payday(target_date: date, payday_day: int, max_day: int = 30) -> int:
    """Compute 1-based day index since the last payday, clamped to [1, max_day].

    Payday itself is Day 1 (highest rate).
    """
    last_pd = last_payday_on_or_before(target_date, payday_day)
    raw_days = (target_date - last_pd).days + 1
    return max(1, min(raw_days, max_day))


def due_date_for_loan(loan_date: date, payday_day: int, grace_days: int = 7) -> date:
    """Return the repayment deadline: next payday after loan_date + grace_days."""
    return next_payday_after(loan_date, payday_day) + timedelta(days=grace_days)


def lookup_rate(rates: dict[int, float], day: int) -> float:
    """Lookup interest rate for a given day, clamping to available bounds."""
    if not rates:
        raise ValueError("Interest rate table is empty")
    min_day = min(rates.keys())
    max_day = max(rates.keys())
    clamped = max(min_day, min(day, max_day))
    if clamped in rates:
        return rates[clamped]
    # Fallback to nearest lower key if sparse
    lower_keys = [k for k in rates.keys() if k <= clamped]
    return rates[max(lower_keys)]


@dataclass(frozen=True)
class LoanCalculation:
    principal: float
    interest_rate: float
    interest_amount: float
    total_due: float


def calculate_loan(principal: float, rate_percent: float) -> LoanCalculation:
    """Calculate interest and total due, rounding up to full zloty (ROUND_CEILING)."""
    if principal <= 0:
        raise ValueError("principal must be > 0")
    if rate_percent < 0:
        raise ValueError("rate_percent must be >= 0")

    p_dec = Decimal(str(principal)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    r_dec = Decimal(str(rate_percent))
    exact_total = p_dec + (p_dec * r_dec / Decimal("100"))
    total_dec = exact_total.quantize(WHOLE_UNIT, rounding=ROUND_CEILING)
    interest_dec = (total_dec - p_dec).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    return LoanCalculation(
        principal=float(p_dec),
        interest_rate=float(r_dec),
        interest_amount=float(interest_dec),
        total_due=float(total_dec),
    )


def calculate_penalty(principal: float, penalty_percent: float = 15.0) -> float:
    """Calculate late penalty as penalty_percent of principal, rounded up to full zloty."""
    if principal <= 0:
        raise ValueError("principal must be > 0")
    if penalty_percent < 0:
        raise ValueError("penalty_percent must be >= 0")

    p_dec = Decimal(str(principal)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    r_dec = Decimal(str(penalty_percent))
    penalty_dec = (p_dec * r_dec / Decimal("100")).quantize(WHOLE_UNIT, rounding=ROUND_CEILING)
    return float(penalty_dec)
