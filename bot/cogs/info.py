"""Read-only informational commands: /saldo, /historia, /kalkulator, /tabela, /rekordy, /eksport."""

from __future__ import annotations

import io
from typing import Literal, TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from bot.calculator import calculate_loan, days_since_payday, due_date_for_loan, lookup_rate
from bot.formatting import (
    build_dashboard_embed,
    build_history_embed,
    build_rate_table_embed,
    build_records_embed,
    fmt_money,
    fmt_pct,
)

if TYPE_CHECKING:
    from bot.main import LichwaBot


class InfoCog(commands.Cog):
    def __init__(self, bot: LichwaBot) -> None:
        self.bot = bot

    @app_commands.command(name="saldo", description="Pokaż aktualne saldo i listę aktywnych pożyczek")
    @app_commands.describe(pozyczkobiorca="Opcjonalnie: filtruj po konkretnym pożyczkobiorcy")
    async def saldo(
        self,
        interaction: discord.Interaction,
        pozyczkobiorca: discord.Member | None = None,
    ) -> None:
        settings = await self.bot.db.get_all_settings()
        payday_day = int(settings.get("payday_day", "10"))
        grace_days = int(settings.get("grace_days", "7"))
        penalty_rate = float(settings.get("penalty_rate", "15.0"))
        currency = settings.get("currency", "zł")

        filter_borrower = str(pozyczkobiorca.id) if pozyczkobiorca is not None else None
        display_borrower = filter_borrower or (settings.get("borrower_id") or None)

        rates = await self.bot.db.get_interest_rates()
        today = self.bot.today()
        today_day = days_since_payday(today, payday_day, max_day=max(rates.keys()))
        today_rate = lookup_rate(rates, today_day)

        summary = await self.bot.db.get_debt_summary(borrower_id=filter_borrower)
        active_loans = await self.bot.db.list_loans(
            status="ACTIVE", borrower_id=filter_borrower, limit=50, oldest_first=True
        )

        embed = build_dashboard_embed(
            summary=summary,
            active_loans=active_loans,
            today=today,
            today_day=today_day,
            today_rate=today_rate,
            payday_day=payday_day,
            grace_days=grace_days,
            penalty_rate=penalty_rate,
            currency=currency,
            borrower_id=display_borrower,
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="historia", description="Pokaż historię pożyczek i operacji")
    @app_commands.describe(
        limit="Liczba pożyczek do pokazania (domyślnie 10)",
        status="Filtr statusu pożyczek",
    )
    async def historia(
        self,
        interaction: discord.Interaction,
        limit: app_commands.Range[int, 1, 30] = 10,
        status: Literal["wszystkie", "aktywne", "splacone", "anulowane"] = "wszystkie",
    ) -> None:
        status_map = {
            "wszystkie": None,
            "aktywne": "ACTIVE",
            "splacone": "PAID",
            "anulowane": "CANCELLED",
        }
        currency = await self.bot.db.get_setting("currency", "zł")
        loans = await self.bot.db.list_loans(status=status_map[status], limit=limit)
        transactions = await self.bot.db.list_transactions(limit=8)
        embed = build_history_embed(loans, transactions, currency=currency, status_label=status)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="kalkulator", description="Oblicz odsetki i kwotę do zwrotu bez zapisywania pożyczki")
    @app_commands.describe(
        kwota="Kwota do przeliczenia",
        dni_od_wyplaty="Opcjonalnie: sprawdź dla konkretnego dnia od wypłaty (1-30)",
    )
    async def kalkulator(
        self,
        interaction: discord.Interaction,
        kwota: app_commands.Range[float, 0.01, 1_000_000.0],
        dni_od_wyplaty: app_commands.Range[int, 1, 31] | None = None,
    ) -> None:
        settings = await self.bot.db.get_all_settings()
        payday_day = int(settings.get("payday_day", "10"))
        grace_days = int(settings.get("grace_days", "7"))
        currency = settings.get("currency", "zł")

        rates = await self.bot.db.get_interest_rates()
        today = self.bot.today()
        day_idx = (
            dni_od_wyplaty
            if dni_od_wyplaty is not None
            else days_since_payday(today, payday_day, max_day=max(rates.keys()))
        )
        rate = lookup_rate(rates, day_idx)
        calc = calculate_loan(kwota, rate)
        due = due_date_for_loan(today, payday_day, grace_days)

        embed = discord.Embed(
            title="🧮 Kalkulator Pożyczki",
            color=discord.Color.teal(),
        )
        embed.add_field(name="Kwota pożyczki", value=fmt_money(calc.principal, currency), inline=True)
        embed.add_field(
            name="Oprocentowanie",
            value=f"{fmt_pct(calc.interest_rate)} (Dzień {day_idx} od wypłaty)",
            inline=True,
        )
        embed.add_field(name="Odsetki", value=fmt_money(calc.interest_amount, currency), inline=True)
        embed.add_field(name="Łącznie do zwrotu", value=f"**{fmt_money(calc.total_due, currency)}**", inline=True)
        embed.add_field(name="Termin zwrotu (gdyby dziś)", value=due.isoformat(), inline=True)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="tabela", description="Pokaż aktualną tabelę oprocentowania i zasady")
    async def tabela(self, interaction: discord.Interaction) -> None:
        settings = await self.bot.db.get_all_settings()
        payday_day = int(settings.get("payday_day", "10"))
        grace_days = int(settings.get("grace_days", "7"))
        penalty_rate = float(settings.get("penalty_rate", "15.0"))

        rates = await self.bot.db.get_interest_rates()
        today_day = days_since_payday(self.bot.today(), payday_day, max_day=max(rates.keys()))

        embed = build_rate_table_embed(
            rates=rates,
            today_day=today_day,
            payday_day=payday_day,
            penalty_rate=penalty_rate,
            grace_days=grace_days,
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="rekordy", description="Pokaż rekordy pożyczek i statystyki wszech czasów")
    @app_commands.describe(pozyczkobiorca="Opcjonalnie: filtruj po konkretnym pożyczkobiorcy")
    async def rekordy(
        self,
        interaction: discord.Interaction,
        pozyczkobiorca: discord.Member | None = None,
    ) -> None:
        settings = await self.bot.db.get_all_settings()
        currency = settings.get("currency", "zł")
        filter_borrower = str(pozyczkobiorca.id) if pozyczkobiorca is not None else None
        display_borrower = filter_borrower or (settings.get("borrower_id") or None)

        records = await self.bot.db.get_records(borrower_id=filter_borrower)
        embed = build_records_embed(records, currency=currency, borrower_id=display_borrower)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="eksport", description="Wyeksportuj historię pożyczek lub operacji do pliku CSV")
    @app_commands.describe(zakres="Co wyeksportować: pozyczki (domyślnie) lub operacje")
    async def eksport(
        self,
        interaction: discord.Interaction,
        zakres: Literal["pozyczki", "operacje"] = "pozyczki",
    ) -> None:
        today_str = self.bot.today().isoformat()
        if zakres == "pozyczki":
            csv_data = await self.bot.db.export_loans_csv()
            filename = f"lichwabot_pozyczki_{today_str}.csv"
            label = "pożyczek"
        else:
            csv_data = await self.bot.db.export_transactions_csv()
            filename = f"lichwabot_operacje_{today_str}.csv"
            label = "operacji"

        file_obj = discord.File(io.BytesIO(csv_data.encode("utf-8")), filename=filename)
        await interaction.response.send_message(
            content=f"📄 Eksport {label} (`{filename}`):",
            file=file_obj,
        )


async def setup(bot: LichwaBot) -> None:
    await bot.add_cog(InfoCog(bot))
