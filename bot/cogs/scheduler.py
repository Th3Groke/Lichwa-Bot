"""Daily scheduler for dashboard refresh, payday reminders, and overdue alerts."""

from __future__ import annotations

import logging
from datetime import time, timedelta
from typing import TYPE_CHECKING

import discord
from discord.ext import commands, tasks

from bot.calculator import last_payday_on_or_before
from bot.formatting import fmt_money, fmt_pct
from bot.views import OverdueActionView

if TYPE_CHECKING:
    from bot.main import LichwaBot

logger = logging.getLogger("lichwabot.scheduler")


class SchedulerCog(commands.Cog):
    def __init__(self, bot: LichwaBot) -> None:
        self.bot = bot
        self.daily_check.change_interval(
            time=time(hour=bot.config.daily_check_hour, minute=0, tzinfo=bot.config.timezone)
        )
        self.daily_check.start()

    def cog_unload(self) -> None:
        self.daily_check.cancel()

    @tasks.loop(time=time(hour=10, minute=0))
    async def daily_check(self) -> None:
        logger.info("Running daily payday & overdue check...")
        await self.bot.refresh_dashboard()

        channel = await self.bot.get_configured_channel()
        if channel is None:
            return

        settings = await self.bot.db.get_all_settings()
        payday_day = int(settings.get("payday_day", "10"))
        grace_days = int(settings.get("grace_days", "7"))
        penalty_rate = float(settings.get("penalty_rate", "15.0"))
        auto_penalty = settings.get("auto_penalty") == "1"
        currency = settings.get("currency", "zł")
        borrower_id = settings.get("borrower_id")
        lender_id = settings.get("lender_id")

        today = self.bot.today()
        today_iso = today.isoformat()
        last_pd = last_payday_on_or_before(today, payday_day)
        days_after_pd = (today - last_pd).days

        summary = await self.bot.db.get_debt_summary()

        # 1. Payday reminder (day 0 after payday)
        if (
            days_after_pd == 0
            and summary.total_remaining > 0
            and settings.get("last_payday_reminder") != today_iso
        ):
            deadline = last_pd + timedelta(days=grace_days)
            await self.bot.db.update_peak_debt(today_iso)
            mention = f"<@{borrower_id}> " if borrower_id else ""
            embed = discord.Embed(
                title="💸 Dzień wypłaty — przypomnienie o spłacie",
                description=(
                    f"{mention}Dziś dzień wypłaty! Aktualne saldo do spłaty wynosi "
                    f"**{fmt_money(summary.total_remaining, currency)}**.\n"
                    f"Termin bez kary ({grace_days} dni po wypłacie): **{deadline.isoformat()}**."
                ),
                color=discord.Color.gold(),
            )
            await channel.send(embed=embed)
            await self.bot.db.set_setting("last_payday_reminder", today_iso)

        # 2. One-day warning before grace period ends
        if (
            grace_days >= 2
            and days_after_pd == grace_days - 1
            and summary.total_remaining > 0
            and settings.get("last_warning_reminder") != today_iso
        ):
            await self.bot.db.update_peak_debt(today_iso)
            mention = f"<@{borrower_id}> " if borrower_id else ""
            embed = discord.Embed(
                title="⏰ Ostatni dzień na spłatę bez kary!",
                description=(
                    f"{mention}Jutro mija {grace_days}-dniowy termin od wypłaty. "
                    f"Pozostałe saldo: **{fmt_money(summary.total_remaining, currency)}**.\n"
                    f"Brak zwrotu lub uzgodnienia z pożyczkodawcą skutkuje karą **{fmt_pct(penalty_rate)}**."
                ),
                color=discord.Color.orange(),
            )
            await channel.send(embed=embed)
            await self.bot.db.set_setting("last_warning_reminder", today_iso)

        # 3. Overdue loans past due_date (and not extended)
        overdue = await self.bot.db.get_overdue_loans(today, unpenalized_only=True)
        if not overdue:
            return

        if auto_penalty:
            lines = []
            for loan in overdue:
                updated, pen = await self.bot.db.apply_penalty(
                    loan_id=loan.id,
                    penalty_percent=penalty_rate,
                    actor_id=None,
                    note=f"Automatyczna kara ({fmt_pct(penalty_rate)}) po upływie terminu",
                )
                lines.append(
                    f"`#{updated.id}`: **+{fmt_money(pen, currency)}** "
                    f"(do spłaty: **{fmt_money(updated.remaining, currency)}**)"
                )
            await self.bot.db.update_peak_debt(today_iso)
            mention = f"<@{borrower_id}> " if borrower_id else ""
            embed = discord.Embed(
                title=f"⚠️ Automatycznie nałożono karę ({fmt_pct(penalty_rate)})",
                description=f"{mention}Minął termin zwrotu bez uzgodnionego odroczenia:\n" + "\n".join(lines),
                color=discord.Color.red(),
            )
            await channel.send(embed=embed)
            await self.bot.refresh_dashboard()
        else:
            lender_mention = f"<@{lender_id}> " if lender_id else ""
            lines = [
                f"`#{loan.id}` — pozostało **{fmt_money(loan.remaining, currency)}** "
                f"(kapitał {fmt_money(loan.principal, currency)}, termin {loan.due_date})"
                for loan in overdue
            ]
            embed = discord.Embed(
                title="🚨 Pożyczki po terminie zwrotu",
                description=(
                    f"{lender_mention}Poniższe pożyczki przekroczyły termin zwrotu ({grace_days} dni po wypłacie):\n"
                    + "\n".join(lines)
                    + f"\n\nWybierz akcję poniżej (kara: **{fmt_pct(penalty_rate)}** podstawy):"
                ),
                color=discord.Color.red(),
            )
            view = OverdueActionView(
                bot=self.bot,
                loan_ids=[loan.id for loan in overdue],
                penalty_rate=penalty_rate,
                currency=currency,
            )
            await channel.send(embed=embed, view=view)

    @daily_check.before_loop
    async def before_daily_check(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: LichwaBot) -> None:
    await bot.add_cog(SchedulerCog(bot))
