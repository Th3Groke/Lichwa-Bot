"""Loan lifecycle slash commands: /pozyczka, /wniosek, /splata, /kara, /odroczenie, /anuluj."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from bot.calculator import (
    calculate_loan,
    days_since_payday,
    due_date_for_loan,
    lookup_rate,
)
from bot.formatting import (
    build_loan_embed,
    build_repayment_embed,
    fmt_money,
    fmt_pct,
)
from bot.views import LoanRequestView

if TYPE_CHECKING:
    from bot.main import LichwaBot


class LoansCog(commands.Cog):
    def __init__(self, bot: LichwaBot) -> None:
        self.bot = bot

    @app_commands.command(name="pozyczka", description="Zapisz nową pożyczkę (tylko pożyczkodawca)")
    @app_commands.describe(
        kwota="Pożyczana kwota (np. 200 lub 150.50)",
        opis="Opcjonalny opis / cel pożyczki",
        dni_od_wyplaty="Opcjonalne ręczne nadpisanie dnia od wypłaty (1-30)",
        procent="Opcjonalne ręczne nadpisanie stawki oprocentowania (%)",
        pozyczkobiorca="Opcjonalnie: wskaż pożyczkobiorcę (domyślnie z konfiguracji)",
    )
    async def pozyczka(
        self,
        interaction: discord.Interaction,
        kwota: app_commands.Range[float, 0.01, 1_000_000.0],
        opis: str = "",
        dni_od_wyplaty: app_commands.Range[int, 1, 31] | None = None,
        procent: app_commands.Range[float, 0.0, 500.0] | None = None,
        pozyczkobiorca: discord.Member | None = None,
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może zapisywać pożyczki. Użyj `/wniosek`, aby poprosić o pożyczkę.",
                ephemeral=True,
            )
            return

        settings = await self.bot.db.get_all_settings()
        payday_day = int(settings.get("payday_day", "10"))
        grace_days = int(settings.get("grace_days", "7"))
        currency = settings.get("currency", "zł")
        borrower_id = (
            str(pozyczkobiorca.id)
            if pozyczkobiorca is not None
            else (settings.get("borrower_id") or None)
        )

        rates = await self.bot.db.get_interest_rates()
        today = self.bot.today()
        day_idx = (
            dni_od_wyplaty
            if dni_od_wyplaty is not None
            else days_since_payday(today, payday_day, max_day=max(rates.keys()))
        )
        rate = procent if procent is not None else lookup_rate(rates, day_idx)
        calc = calculate_loan(kwota, rate)
        due = due_date_for_loan(today, payday_day, grace_days)

        prev_records = await self.bot.db.get_records()
        prev_max_single = (
            prev_records.biggest_single_loan.principal
            if prev_records.biggest_single_loan is not None
            else 0.0
        )

        loan = await self.bot.db.create_loan(
            borrower_id=borrower_id,
            lender_id=str(interaction.user.id),
            principal=calc.principal,
            days_since_payday=day_idx,
            interest_rate=calc.interest_rate,
            interest_amount=calc.interest_amount,
            due_date=due,
            description=opis,
        )
        is_new_peak, new_peak = await self.bot.db.update_peak_debt(today.isoformat())

        embed = build_loan_embed(loan, currency)
        badges: list[str] = []
        if prev_records.total_loans_count > 0 and loan.principal > prev_max_single:
            badges.append(f"🥇 Najwyższa pojedyncza pożyczka ({fmt_money(loan.principal, currency)})!")
        if prev_records.total_loans_count > 0 and is_new_peak:
            badges.append(f"📈 Nowy rekord łącznego zadłużenia ({fmt_money(new_peak, currency)})!")
        if badges:
            embed.add_field(name="🏆 NOWY REKORD!", value="\n".join(badges), inline=False)

        await interaction.response.send_message(embed=embed)
        await self.bot.refresh_dashboard()

    @app_commands.command(name="wniosek", description="Wyślij prośbę o pożyczkę do zatwierdzenia przez pożyczkodawcę")
    @app_commands.describe(
        kwota="Wnioskowana kwota",
        opis="Opcjonalny opis / powód pożyczki",
    )
    async def wniosek(
        self,
        interaction: discord.Interaction,
        kwota: app_commands.Range[float, 0.01, 1_000_000.0],
        opis: str = "",
    ) -> None:
        settings = await self.bot.db.get_all_settings()
        if settings.get("requests_enabled", "1") != "1":
            await interaction.response.send_message(
                "❌ Składanie wniosków (`/wniosek`) jest obecnie wyłączone przez pożyczkodawcę.",
                ephemeral=True,
            )
            return

        payday_day = int(settings.get("payday_day", "10"))
        currency = settings.get("currency", "zł")
        lender_id = settings.get("lender_id")

        rates = await self.bot.db.get_interest_rates()
        today = self.bot.today()
        day_idx = days_since_payday(today, payday_day, max_day=max(rates.keys()))
        rate = lookup_rate(rates, day_idx)
        calc = calculate_loan(kwota, rate)

        embed = discord.Embed(
            title="📩 Nowy wniosek o pożyczkę",
            description=f"Wnioskodawca: {interaction.user.mention}",
            color=discord.Color.gold(),
        )
        embed.add_field(name="Kwota", value=fmt_money(calc.principal, currency), inline=True)
        embed.add_field(
            name="Dzisiejsza stawka",
            value=f"{fmt_pct(calc.interest_rate)} (Dzień {day_idx})",
            inline=True,
        )
        embed.add_field(name="Odsetki", value=fmt_money(calc.interest_amount, currency), inline=True)
        embed.add_field(
            name="Łącznie do zwrotu",
            value=f"**{fmt_money(calc.total_due, currency)}**",
            inline=True,
        )
        if opis:
            embed.add_field(name="Opis", value=opis, inline=False)

        view = LoanRequestView(
            bot=self.bot,
            borrower_id=interaction.user.id,
            principal=calc.principal,
            days_since_payday=day_idx,
            interest_rate=calc.interest_rate,
            description=opis,
            currency=currency,
        )
        content = f"<@{lender_id}> — nowy wniosek o pożyczkę!" if lender_id else None
        await interaction.response.send_message(content=content, embed=embed, view=view)

    @app_commands.command(name="splata", description="Zaksięguj spłatę pożyczki (tylko pożyczkodawca)")
    @app_commands.describe(
        kwota="Spłacona kwota",
        pozyczka_id="Opcjonalnie: ID konkretnej pożyczki (domyślnie spłaca najstarsze FIFO)",
        opis="Opcjonalna notatka do spłaty",
    )
    async def splata(
        self,
        interaction: discord.Interaction,
        kwota: app_commands.Range[float, 0.01, 1_000_000.0],
        pozyczka_id: int | None = None,
        opis: str = "",
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może księgować spłaty.", ephemeral=True
            )
            return

        currency = await self.bot.db.get_setting("currency", "zł")
        try:
            applied, leftover = await self.bot.db.record_repayment(
                amount=kwota,
                actor_id=str(interaction.user.id),
                loan_id=pozyczka_id,
                note=opis,
            )
        except ValueError as exc:
            await interaction.response.send_message(f"❌ {exc}", ephemeral=True)
            return

        summary = await self.bot.db.get_debt_summary()
        embed = build_repayment_embed(applied, leftover, summary, currency)
        await interaction.response.send_message(embed=embed)
        await self.bot.refresh_dashboard()

    @app_commands.command(name="kara", description="Nałóż karę za brak zwrotu po terminie (tylko pożyczkodawca)")
    @app_commands.describe(
        pozyczka_id="Opcjonalnie: ID pożyczki (domyślnie wszystkie przeterminowane)",
        procent="Opcjonalnie: procent kary od podstawy oprocentowania (domyślnie z konfiguracji, 15%)",
    )
    async def kara(
        self,
        interaction: discord.Interaction,
        pozyczka_id: int | None = None,
        procent: app_commands.Range[float, 0.1, 200.0] | None = None,
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może nakładać kary.", ephemeral=True
            )
            return

        settings = await self.bot.db.get_all_settings()
        penalty_rate = procent if procent is not None else float(settings.get("penalty_rate", "15.0"))
        currency = settings.get("currency", "zł")

        if pozyczka_id is not None:
            target_ids = [pozyczka_id]
        else:
            overdue = await self.bot.db.get_overdue_loans(self.bot.today(), unpenalized_only=True)
            if not overdue:
                await interaction.response.send_message(
                    "ℹ️ Brak przeterminowanych pożyczek bez nałożonej kary.", ephemeral=True
                )
                return
            target_ids = [loan.id for loan in overdue]

        lines = []
        for lid in target_ids:
            try:
                loan, pen = await self.bot.db.apply_penalty(
                    loan_id=lid,
                    penalty_percent=penalty_rate,
                    actor_id=str(interaction.user.id),
                )
                lines.append(
                    f"`#{loan.id}`: **+{fmt_money(pen, currency)}** "
                    f"(pozostało do spłaty: **{fmt_money(loan.remaining, currency)}**)"
                )
            except ValueError as exc:
                lines.append(f"❌ {exc}")

        await self.bot.db.update_peak_debt(self.bot.today().isoformat())
        embed = discord.Embed(
            title=f"⚠️ Nałożono karę ({fmt_pct(penalty_rate)} podstawy)",
            description="\n".join(lines),
            color=discord.Color.red(),
        )
        await interaction.response.send_message(embed=embed)
        await self.bot.refresh_dashboard()

    @app_commands.command(name="odroczenie", description="Udziel uzgodnionego odroczenia spłaty (tylko pożyczkodawca)")
    @app_commands.describe(
        pozyczka_id="ID pożyczki",
        dni="O ile dni przedłużyć termin zwrotu (1-365)",
        do_dnia="Alternatywnie: konkretna data zwrotu RRRR-MM-DD (np. 2026-06-25)",
        powod="Opcjonalny powód / notatka",
    )
    async def odroczenie(
        self,
        interaction: discord.Interaction,
        pozyczka_id: int,
        dni: app_commands.Range[int, 1, 365] | None = None,
        do_dnia: str | None = None,
        powod: str = "",
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może udzielać odroczeń.", ephemeral=True
            )
            return

        if (dni is None and do_dnia is None) or (dni is not None and do_dnia is not None):
            await interaction.response.send_message(
                "❌ Podaj dokładnie jeden parametr: `dni` (np. `14`) **albo** `do_dnia` (np. `2026-06-25`).",
                ephemeral=True,
            )
            return

        if dni is not None:
            existing = await self.bot.db.get_loan(pozyczka_id)
            if existing is None or existing.status != "ACTIVE":
                await interaction.response.send_message(
                    f"❌ Aktywna pożyczka #{pozyczka_id} nie istnieje.", ephemeral=True
                )
                return
            base_due = date.fromisoformat(existing.due_date)
            if existing.extension_until:
                ext_existing = date.fromisoformat(existing.extension_until)
                if ext_existing > base_due:
                    base_due = ext_existing
            base_date = max(base_due, self.bot.today())
            ext_date = base_date + timedelta(days=dni)
        else:
            assert do_dnia is not None
            try:
                ext_date = date.fromisoformat(do_dnia.strip())
            except ValueError:
                await interaction.response.send_message(
                    "❌ Nieprawidłowy format daty. Użyj `RRRR-MM-DD`, np. `2026-06-25`.",
                    ephemeral=True,
                )
                return

        try:
            loan = await self.bot.db.grant_extension(
                loan_id=pozyczka_id,
                extension_until=ext_date,
                actor_id=str(interaction.user.id),
                reason=powod,
            )
        except ValueError as exc:
            await interaction.response.send_message(f"❌ {exc}", ephemeral=True)
            return

        days_info = f" (+{dni} dni)" if dni is not None else ""
        embed = discord.Embed(
            title=f"📅 Odroczono pożyczkę #{loan.id}",
            description=(
                f"Uzgodniono z pożyczkodawcą nowy termin zwrotu: **{ext_date.isoformat()}**{days_info}."
                + (f"\nPowód: {powod}" if powod else "")
            ),
            color=discord.Color.blue(),
        )
        await interaction.response.send_message(embed=embed)
        await self.bot.refresh_dashboard()

    @app_commands.command(name="anuluj", description="Anuluj błędnie wpisaną pożyczkę (tylko pożyczkodawca)")
    @app_commands.describe(pozyczka_id="ID pożyczki do anulowania")
    async def anuluj(self, interaction: discord.Interaction, pozyczka_id: int) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może anulować pożyczki.", ephemeral=True
            )
            return

        currency = await self.bot.db.get_setting("currency", "zł")
        try:
            loan = await self.bot.db.cancel_loan(
                loan_id=pozyczka_id,
                actor_id=str(interaction.user.id),
            )
        except ValueError as exc:
            await interaction.response.send_message(f"❌ {exc}", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"🗑️ Anulowano pożyczkę #{loan.id}",
            description=f"Pożyczka na kwotę {fmt_money(loan.principal, currency)} została oznaczona jako anulowana.",
            color=discord.Color.dark_grey(),
        )
        await interaction.response.send_message(embed=embed)
        await self.bot.refresh_dashboard()


async def setup(bot: LichwaBot) -> None:
    await bot.add_cog(LoansCog(bot))
