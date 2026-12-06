"""Polish Discord Embed formatters for LichwaBot."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import discord

from bot.calculator import next_payday_after
from bot.database import DebtSummary, Loan, LoanRecords, Transaction


def fmt_money(amount: float, currency: str = "zł") -> str:
    return f"{amount:,.2f}".replace(",", " ").replace(".", ",") + f" {currency}"


def fmt_pct(rate: float) -> str:
    return f"{rate:.2f}".replace(".", ",") + "%"


def fmt_date_short(iso_str: str) -> str:
    try:
        return datetime.fromisoformat(iso_str).strftime("%Y-%m-%d")
    except ValueError:
        return iso_str[:10]


def build_dashboard_embed(
    *,
    summary: DebtSummary,
    active_loans: list[Loan],
    today: date,
    today_day: int,
    today_rate: float,
    payday_day: int,
    grace_days: int,
    penalty_rate: float,
    currency: str,
    borrower_id: str | None = None,
) -> discord.Embed:
    color = discord.Color.red() if summary.total_remaining > 0 else discord.Color.green()
    embed = discord.Embed(
        title="💰 Tablica Długu — LichwaBot",
        color=color,
        timestamp=datetime.now(),
    )

    if borrower_id:
        embed.description = f"Pożyczkobiorca: <@{borrower_id}>"

    next_pd = next_payday_after(today, payday_day)
    deadline = next_pd + timedelta(days=grace_days)

    embed.add_field(
        name="📊 Aktualne saldo do spłaty",
        value=f"**{fmt_money(summary.total_remaining, currency)}**",
        inline=True,
    )
    embed.add_field(
        name="📈 Dzisiejsza stawka",
        value=f"**{fmt_pct(today_rate)}** (Dzień {today_day} od wypłaty)",
        inline=True,
    )
    embed.add_field(
        name="🗓️ Następna wypłata",
        value=f"{next_pd.isoformat()} (termin zwrotu: {deadline.isoformat()})",
        inline=False,
    )

    if summary.active_count > 0:
        breakdown = (
            f"Kapitał: **{fmt_money(summary.total_principal, currency)}**\n"
            f"Odsetki: **{fmt_money(summary.total_interest, currency)}**\n"
            f"Kary: **{fmt_money(summary.total_penalties, currency)}**\n"
            f"Spłacono: **{fmt_money(summary.total_paid, currency)}**"
        )
        embed.add_field(name="🧾 Podsumowanie aktywnych pożyczek", value=breakdown, inline=False)

        lines: list[str] = []
        for loan in active_loans[:15]:
            desc = f" — {loan.description}" if loan.description else ""
            ext = f" (odroczona do {loan.extension_until})" if loan.extension_until else ""
            pen = f" ⚠️+{fmt_money(loan.penalty_amount, currency)}" if loan.penalty_amount > 0 else ""
            lines.append(
                f"`#{loan.id}` **{fmt_money(loan.remaining, currency)}** / "
                f"{fmt_money(loan.total_due, currency)} "
                f"({fmt_pct(loan.interest_rate)}, termin: {loan.due_date}){pen}{ext}{desc}"
            )
        if len(active_loans) > 15:
            lines.append(f"... i {len(active_loans) - 15} więcej (użyj `/saldo`).")

        embed.add_field(
            name=f"📋 Aktywne pożyczki ({summary.active_count})",
            value="\n".join(lines),
            inline=False,
        )
    else:
        embed.add_field(
            name="✅ Brak aktywnych pożyczek",
            value="Konto czyste! Wszystko spłacone.",
            inline=False,
        )

    embed.set_footer(
        text=(
            f"Wypłata: {payday_day}. dnia miesiąca | "
            f"Kara za zwłokę >{grace_days} dni po wypłacie: {fmt_pct(penalty_rate)}"
        )
    )
    return embed


def build_loan_embed(loan: Loan, currency: str = "zł") -> discord.Embed:
    embed = discord.Embed(
        title=f"💸 Zapisano pożyczkę #{loan.id}",
        color=discord.Color.orange(),
        timestamp=datetime.now(),
    )
    if loan.borrower_id:
        embed.description = f"Pożyczkobiorca: <@{loan.borrower_id}>"
    embed.add_field(name="Kwota pożyczki", value=fmt_money(loan.principal, currency), inline=True)
    embed.add_field(
        name="Oprocentowanie",
        value=f"{fmt_pct(loan.interest_rate)} (Dzień {loan.days_since_payday})",
        inline=True,
    )
    embed.add_field(name="Odsetki", value=fmt_money(loan.interest_amount, currency), inline=True)
    embed.add_field(name="Do zwrotu", value=f"**{fmt_money(loan.total_due, currency)}**", inline=True)
    embed.add_field(name="Termin zwrotu", value=loan.due_date, inline=True)
    if loan.description:
        embed.add_field(name="Opis", value=loan.description, inline=False)
    return embed


def build_repayment_embed(
    applied: list[tuple[Loan, float]],
    leftover: float,
    summary: DebtSummary,
    currency: str = "zł",
) -> discord.Embed:
    embed = discord.Embed(
        title="✅ Zaksięgowano spłatę",
        color=discord.Color.green(),
        timestamp=datetime.now(),
    )
    lines = []
    for loan, paid_now in applied:
        status_txt = "SPŁACONA ✅" if loan.status == "PAID" else f"pozostało {fmt_money(loan.remaining, currency)}"
        lines.append(f"`#{loan.id}`: **+{fmt_money(paid_now, currency)}** ({status_txt})")
    embed.add_field(name="Rozliczenie", value="\n".join(lines), inline=False)
    if leftover > 0:
        embed.add_field(
            name="ℹ️ Nadpłata",
            value=f"Pozostała niewykorzystana kwota: **{fmt_money(leftover, currency)}**",
            inline=False,
        )
    embed.add_field(
        name="Pozostałe saldo całkowite",
        value=f"**{fmt_money(summary.total_remaining, currency)}**",
        inline=False,
    )
    return embed


def build_rate_table_embed(
    *,
    rates: dict[int, float],
    today_day: int,
    payday_day: int,
    penalty_rate: float,
    grace_days: int,
) -> discord.Embed:
    embed = discord.Embed(
        title="📊 Tabela Oprocentowania (Dni od wypłaty)",
        color=discord.Color.blue(),
    )

    sorted_days = sorted(rates.keys())
    half = (len(sorted_days) + 1) // 2
    left_days = sorted_days[:half]
    right_days = sorted_days[half:]

    rows: list[str] = ["Dzień | Stawka   || Dzień | Stawka"]
    rows.append("------+----------++-------+---------")
    for idx in range(half):
        d1 = left_days[idx]
        m1 = "◀" if d1 == today_day else " "
        left_str = f"  {d1:>2}  | {rates[d1]:>5.2f}% {m1}"
        if idx < len(right_days):
            d2 = right_days[idx]
            m2 = "◀" if d2 == today_day else " "
            right_str = f"  {d2:>2}  | {rates[d2]:>5.2f}% {m2}"
        else:
            right_str = ""
        rows.append(f"{left_str} || {right_str}")

    embed.description = "```\n" + "\n".join(rows) + "\n```"
    embed.add_field(
        name="📌 Zasady",
        value=(
            f"• Dzień wypłaty: **{payday_day}. dzień miesiąca** (dziś: **Dzień {today_day}**).\n"
            f"• Brak zwrotu w ciągu **{grace_days} dni** po wypłacie, bez uzgodnienia z pożyczkodawcą, "
            f"skutkuje nałożeniem kary w wysokości **{fmt_pct(penalty_rate)}** podstawy oprocentowania.\n"
            f"• Pożyczkodawca zastrzega sobie prawo do zmiany stawki oprocentowania, "
            f"po uprzednim powiadomieniu pożyczkobiorcy."
        ),
        inline=False,
    )
    return embed


def build_history_embed(
    loans: list[Loan],
    transactions: list[Transaction],
    currency: str = "zł",
    status_label: str = "wszystkie",
) -> discord.Embed:
    embed = discord.Embed(
        title=f"📜 Historia pożyczek ({status_label})",
        color=discord.Color.blurple(),
        timestamp=datetime.now(),
    )
    if not loans:
        embed.description = "Brak wpisów dla wybranego filtra."
        return embed

    status_icons = {"ACTIVE": "🟡", "PAID": "🟢", "CANCELLED": "⚫"}
    lines = []
    for loan in loans[:15]:
        icon = status_icons.get(loan.status, "⚪")
        desc = f" — {loan.description}" if loan.description else ""
        lines.append(
            f"{icon} `#{loan.id}` [{fmt_date_short(loan.created_at)}] "
            f"{fmt_money(loan.principal, currency)} @ {fmt_pct(loan.interest_rate)} "
            f"→ **{fmt_money(loan.total_due, currency)}** "
            f"(spłacono {fmt_money(loan.amount_paid, currency)}){desc}"
        )
    embed.add_field(name="Pożyczki", value="\n".join(lines), inline=False)

    if transactions:
        tx_icons = {
            "LOAN": "💸",
            "REPAYMENT": "✅",
            "PENALTY": "⚠️",
            "EXTENSION": "📅",
            "CANCEL": "🗑️",
        }
        tx_lines = []
        for tx in transactions[:8]:
            ic = tx_icons.get(tx.type, "•")
            loan_ref = f"#{tx.loan_id}" if tx.loan_id else ""
            amt = fmt_money(tx.amount, currency) if tx.amount > 0 else ""
            note = f" — {tx.note}" if tx.note else ""
            tx_lines.append(f"{ic} [{fmt_date_short(tx.created_at)}] {tx.type} {loan_ref} {amt}{note}")
        embed.add_field(name="Ostatnie operacje", value="\n".join(tx_lines), inline=False)

    return embed


def build_records_embed(
    records: LoanRecords,
    currency: str = "zł",
    borrower_id: str | None = None,
) -> discord.Embed:
    embed = discord.Embed(
        title="🏆 Rekordy i Statystyki — LichwaBot",
        color=discord.Color.gold(),
        timestamp=datetime.now(),
    )
    if borrower_id:
        embed.description = f"Pożyczkobiorca: <@{borrower_id}>"

    if records.total_loans_count == 0:
        embed.description = (embed.description + "\n\n" if embed.description else "") + (
            "Brak zapisanych pożyczek — jeszcze nie ustanowiono żadnych rekordów."
        )
        return embed

    if records.biggest_single_loan is not None:
        big = records.biggest_single_loan
        desc = f" — *{big.description}*" if big.description else ""
        embed.add_field(
            name="🥇 Najwyższa pojedyncza pożyczka",
            value=(
                f"**{fmt_money(big.principal, currency)}** "
                f"(`#{big.id}`, {fmt_date_short(big.created_at)}, {fmt_pct(big.interest_rate)}){desc}"
            ),
            inline=False,
        )

    peak_date_txt = f" ({records.peak_debt_date})" if records.peak_debt_date else ""
    embed.add_field(
        name="📈 Rekord łącznego zadłużenia",
        value=f"**{fmt_money(records.peak_debt, currency)}**{peak_date_txt}",
        inline=True,
    )

    if records.highest_rate_loan is not None:
        hr = records.highest_rate_loan
        embed.add_field(
            name="🔥 Najwyższe oprocentowanie",
            value=f"**{fmt_pct(hr.interest_rate)}** (`#{hr.id}`, Dzień {hr.days_since_payday})",
            inline=True,
        )

    stats_text = (
        f"Liczba pożyczek: **{records.total_loans_count}** "
        f"(aktywne: {records.active_loans_count}, spłacone: {records.paid_loans_count})\n"
        f"Łącznie pożyczono: **{fmt_money(records.total_borrowed, currency)}**\n"
        f"Średnia pożyczka: **{fmt_money(records.average_loan, currency)}**\n"
        f"Łącznie naliczonych odsetek: **{fmt_money(records.total_interest_charged, currency)}**\n"
        f"Łącznie kar ({records.penalties_count}x): **{fmt_money(records.total_penalties_charged, currency)}**\n"
        f"Łącznie spłacono: **{fmt_money(records.total_repaid, currency)}**"
    )
    embed.add_field(name="📊 Statystyki wszech czasów", value=stats_text, inline=False)
    return embed
