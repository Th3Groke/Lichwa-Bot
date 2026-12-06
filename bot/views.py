"""Interactive Discord UI Views (buttons) for LichwaBot."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

import discord

from bot.calculator import calculate_loan, due_date_for_loan
from bot.formatting import build_loan_embed, fmt_money, fmt_pct

if TYPE_CHECKING:
    from bot.main import LichwaBot


class LoanRequestView(discord.ui.View):
    """Approve/Reject buttons for a borrower's loan request."""

    def __init__(
        self,
        *,
        bot: LichwaBot,
        borrower_id: int,
        principal: float,
        days_since_payday: int,
        interest_rate: float,
        description: str,
        currency: str,
    ) -> None:
        super().__init__(timeout=86400)  # 24 hours
        self.bot = bot
        self.borrower_id = borrower_id
        self.principal = principal
        self.days_since_payday = days_since_payday
        self.interest_rate = interest_rate
        self.description = description
        self.currency = currency

    def _disable_all(self) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True

    @discord.ui.button(label="Zatwierdź pożyczkę", style=discord.ButtonStyle.success, emoji="✅")
    async def approve(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może zatwierdzić wniosek.", ephemeral=True
            )
            return

        calc = calculate_loan(self.principal, self.interest_rate)
        payday_day = int(await self.bot.db.get_setting("payday_day", "10"))
        grace_days = int(await self.bot.db.get_setting("grace_days", "7"))
        due = due_date_for_loan(self.bot.today(), payday_day, grace_days)

        prev_records = await self.bot.db.get_records()
        prev_max_single = (
            prev_records.biggest_single_loan.principal
            if prev_records.biggest_single_loan is not None
            else 0.0
        )

        loan = await self.bot.db.create_loan(
            borrower_id=str(self.borrower_id),
            lender_id=str(interaction.user.id),
            principal=calc.principal,
            days_since_payday=self.days_since_payday,
            interest_rate=calc.interest_rate,
            interest_amount=calc.interest_amount,
            due_date=due,
            description=self.description,
        )
        is_new_peak, new_peak = await self.bot.db.update_peak_debt(self.bot.today().isoformat())

        self._disable_all()
        embed = build_loan_embed(loan, self.currency)
        embed.title = f"✅ Wniosek zatwierdzony — Pożyczka #{loan.id}"
        badges: list[str] = []
        if prev_records.total_loans_count > 0 and loan.principal > prev_max_single:
            badges.append(f"🥇 Najwyższa pojedyncza pożyczka ({fmt_money(loan.principal, self.currency)})!")
        if prev_records.total_loans_count > 0 and is_new_peak:
            badges.append(f"📈 Nowy rekord łącznego zadłużenia ({fmt_money(new_peak, self.currency)})!")
        if badges:
            embed.add_field(name="🏆 NOWY REKORD!", value="\n".join(badges), inline=False)

        await interaction.response.edit_message(embed=embed, view=self)
        await self.bot.refresh_dashboard()

    @discord.ui.button(label="Odrzuć", style=discord.ButtonStyle.danger, emoji="❌")
    async def reject(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może odrzucić wniosek.", ephemeral=True
            )
            return

        self._disable_all()
        embed = discord.Embed(
            title="❌ Wniosek o pożyczkę odrzucony",
            description=(
                f"Wniosek <@{self.borrower_id}> na kwotę "
                f"**{fmt_money(self.principal, self.currency)}** został odrzucony przez <@{interaction.user.id}>."
            ),
            color=discord.Color.dark_red(),
        )
        await interaction.response.edit_message(embed=embed, view=self)


class OverdueActionView(discord.ui.View):
    """Lender action buttons attached to overdue loan alerts."""

    def __init__(
        self,
        *,
        bot: LichwaBot,
        loan_ids: list[int],
        penalty_rate: float,
        currency: str,
    ) -> None:
        super().__init__(timeout=86400 * 3)  # 3 days
        self.bot = bot
        self.loan_ids = loan_ids
        self.penalty_rate = penalty_rate
        self.currency = currency

    def _disable_all(self) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True

    @discord.ui.button(label="Nałóż karę", style=discord.ButtonStyle.danger, emoji="⚠️")
    async def apply_penalty(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może nałożyć karę.", ephemeral=True
            )
            return

        applied_lines = []
        for lid in self.loan_ids:
            try:
                loan, pen = await self.bot.db.apply_penalty(
                    loan_id=lid,
                    penalty_percent=self.penalty_rate,
                    actor_id=str(interaction.user.id),
                )
                applied_lines.append(
                    f"`#{loan.id}`: +{fmt_money(pen, self.currency)} "
                    f"(łącznie do zwrotu: **{fmt_money(loan.remaining, self.currency)}**)"
                )
            except ValueError:
                continue

        await self.bot.db.update_peak_debt(self.bot.today().isoformat())
        self._disable_all()
        embed = discord.Embed(
            title=f"⚠️ Nałożono karę ({fmt_pct(self.penalty_rate)})",
            description="\n".join(applied_lines) if applied_lines else "Brak aktywnych pożyczek do obciążenia.",
            color=discord.Color.red(),
        )
        await interaction.response.edit_message(embed=embed, view=self)
        await self.bot.refresh_dashboard()

    @discord.ui.button(label="Uzgodniono odroczenie (+7 dni)", style=discord.ButtonStyle.secondary, emoji="📅")
    async def grant_extension(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może udzielić odroczenia.", ephemeral=True
            )
            return

        new_due = self.bot.today() + timedelta(days=7)
        extended = []
        for lid in self.loan_ids:
            try:
                loan = await self.bot.db.grant_extension(
                    loan_id=lid,
                    extension_until=new_due,
                    actor_id=str(interaction.user.id),
                    reason="Uzgodniono z pożyczkodawcą (przycisk alertu)",
                )
                extended.append(f"`#{loan.id}` → do **{new_due.isoformat()}**")
            except ValueError:
                continue

        self._disable_all()
        embed = discord.Embed(
            title="📅 Udzielono odroczenia spłaty",
            description="\n".join(extended) if extended else "Brak aktywnych pożyczek do odroczenia.",
            color=discord.Color.blue(),
        )
        await interaction.response.edit_message(embed=embed, view=self)
        await self.bot.refresh_dashboard()
