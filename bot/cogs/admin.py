"""Admin & configuration slash command groups: /stawka and /konfiguracja."""

from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from bot.calculator import generate_exponential_rates
from bot.formatting import fmt_pct

if TYPE_CHECKING:
    from bot.main import LichwaBot


class AdminCog(commands.Cog):
    def __init__(self, bot: LichwaBot) -> None:
        self.bot = bot

    stawka_group = app_commands.Group(
        name="stawka",
        description="Zarządzanie tabelą oprocentowania (tylko pożyczkodawca)",
    )

    konfiguracja_group = app_commands.Group(
        name="konfiguracja",
        description="Ustawienia bota, dnia wypłaty, kar i tablicy długu",
    )

    # --- /stawka ---

    @stawka_group.command(name="ustaw", description="Zmień oprocentowanie dla konkretnego dnia od wypłaty")
    @app_commands.describe(
        dzien="Dzień od wypłaty (1-31)",
        procent="Nowa stawka oprocentowania w % (np. 12.5)",
    )
    async def stawka_ustaw(
        self,
        interaction: discord.Interaction,
        dzien: app_commands.Range[int, 1, 31],
        procent: app_commands.Range[float, 0.0, 500.0],
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może zmieniać stawki oprocentowania.", ephemeral=True
            )
            return

        old_rates = await self.bot.db.get_interest_rates()
        old_val = old_rates.get(dzien)
        await self.bot.db.set_interest_rate(dzien, procent)

        borrower_id = await self.bot.db.get_setting("borrower_id")
        mention = f"<@{borrower_id}> " if borrower_id else ""
        old_txt = f"{fmt_pct(old_val)} → " if old_val is not None else ""

        embed = discord.Embed(
            title="📢 Zmiana stawki oprocentowania",
            description=(
                f"{mention}Pożyczkodawca zaktualizował stawkę dla **Dnia {dzien}** od wypłaty: "
                f"{old_txt}**{fmt_pct(procent)}**.\n"
                f"*(Dotyczy wyłącznie nowych pożyczek.)*"
            ),
            color=discord.Color.gold(),
        )
        await interaction.response.send_message(embed=embed)
        await self.bot.refresh_dashboard()

    @stawka_group.command(name="krzywa", description="Wygeneruj całą tabelę oprocentowania krzywą wykładniczą")
    @app_commands.describe(
        max_procent="Stawka w Dniu 1 od wypłaty (np. 15.0)",
        min_procent="Stawka w ostatnim dniu cyklu (np. 1.0)",
        dni="Liczba dni w tabeli (domyślnie 30)",
    )
    async def stawka_krzywa(
        self,
        interaction: discord.Interaction,
        max_procent: app_commands.Range[float, 0.01, 500.0],
        min_procent: app_commands.Range[float, 0.01, 500.0],
        dni: app_commands.Range[int, 2, 31] = 30,
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może zmieniać tabelę oprocentowania.", ephemeral=True
            )
            return

        new_rates = generate_exponential_rates(max_procent, min_procent, days=dni)
        await self.bot.db.replace_interest_rates(new_rates)

        borrower_id = await self.bot.db.get_setting("borrower_id")
        mention = f"<@{borrower_id}> " if borrower_id else ""
        embed = discord.Embed(
            title="📢 Zaktualizowano tabelę oprocentowania",
            description=(
                f"{mention}Wygenerowano nową tabelę ({dni} dni): "
                f"od **{fmt_pct(max_procent)}** (Dzień 1) do **{fmt_pct(min_procent)}** (Dzień {dni}).\n"
                f"Użyj `/tabela`, aby zobaczyć wszystkie stawki."
            ),
            color=discord.Color.gold(),
        )
        await interaction.response.send_message(embed=embed)
        await self.bot.refresh_dashboard()

    @stawka_group.command(name="reset", description="Przywróć domyślną tabelę oprocentowania z obrazka")
    async def stawka_reset(self, interaction: discord.Interaction) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message(
                "Tylko pożyczkodawca może zresetować tabelę.", ephemeral=True
            )
            return

        await self.bot.db.reset_interest_rates()
        borrower_id = await self.bot.db.get_setting("borrower_id")
        mention = f"<@{borrower_id}> " if borrower_id else ""
        embed = discord.Embed(
            title="🔄 Przywrócono domyślną tabelę oprocentowania",
            description=f"{mention}Tabela oprocentowania została zresetowana do wartości bazowych (15,00% → 1,00%).",
            color=discord.Color.blue(),
        )
        await interaction.response.send_message(embed=embed)
        await self.bot.refresh_dashboard()

    # --- /konfiguracja ---

    @konfiguracja_group.command(name="pokaz", description="Wyświetl aktualną konfigurację bota")
    async def konfiguracja_pokaz(self, interaction: discord.Interaction) -> None:
        s = await self.bot.db.get_all_settings()
        lender_txt = f"<@{s['lender_id']}>" if s.get("lender_id") else "nie ustawiono (Administratorzy)"
        borrower_txt = f"<@{s['borrower_id']}>" if s.get("borrower_id") else "nie ustawiono"
        channel_txt = f"<#{s['channel_id']}>" if s.get("channel_id") else "nie ustawiono"
        auto_pen_txt = "TAK (automatycznie)" if s.get("auto_penalty") == "1" else "NIE (przypomnienie + przycisk)"
        requests_txt = "WŁĄCZONE" if s.get("requests_enabled", "1") == "1" else "WYŁĄCZONE"

        embed = discord.Embed(
            title="⚙️ Konfiguracja LichwaBot",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="Dzień wypłaty", value=f"{s.get('payday_day', '10')}. dzień miesiąca", inline=True)
        embed.add_field(name="Kara za zwłokę", value=fmt_pct(float(s.get("penalty_rate", "15.0"))), inline=True)
        embed.add_field(name="Karencja po wypłacie", value=f"{s.get('grace_days', '7')} dni", inline=True)
        embed.add_field(name="Auto-kara", value=auto_pen_txt, inline=True)
        embed.add_field(name="Wnioski (/wniosek)", value=requests_txt, inline=True)
        embed.add_field(name="Waluta", value=s.get("currency", "zł"), inline=True)
        embed.add_field(name="Kanał", value=channel_txt, inline=True)
        embed.add_field(name="Pożyczkodawca", value=lender_txt, inline=True)
        embed.add_field(name="Pożyczkobiorca", value=borrower_txt, inline=True)
        await interaction.response.send_message(embed=embed)

    @konfiguracja_group.command(name="wyplata", description="Ustaw dzień miesiąca wypłaty (1-28)")
    @app_commands.describe(dzien="Dzień miesiąca, w którym przychodzi wypłata (1-28)")
    async def konfiguracja_wyplata(
        self,
        interaction: discord.Interaction,
        dzien: app_commands.Range[int, 1, 28],
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message("Tylko pożyczkodawca może zmieniać konfigurację.", ephemeral=True)
            return
        await self.bot.db.set_setting("payday_day", str(dzien))
        await interaction.response.send_message(f"✅ Ustawiono dzień wypłaty na **{dzien}. dzień miesiąca**.")
        await self.bot.refresh_dashboard()

    @konfiguracja_group.command(name="kara", description="Skonfiguruj zasady kary za brak spłaty po wypłacie")
    @app_commands.describe(
        procent="Wysokość kary w % podstawy oprocentowania (domyślnie 15)",
        dni_karencji="Liczba dni po wypłacie bez kary (domyślnie 7)",
        auto="Czy nakładać karę automatycznie po terminie (False = alert z przyciskiem)",
    )
    async def konfiguracja_kara(
        self,
        interaction: discord.Interaction,
        procent: app_commands.Range[float, 0.0, 200.0] = 15.0,
        dni_karencji: app_commands.Range[int, 1, 30] = 7,
        auto: bool = False,
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message("Tylko pożyczkodawca może zmieniać konfigurację.", ephemeral=True)
            return
        await self.bot.db.set_setting("penalty_rate", str(procent))
        await self.bot.db.set_setting("grace_days", str(dni_karencji))
        await self.bot.db.set_setting("auto_penalty", "1" if auto else "0")
        mode = "automatyczne nakładanie" if auto else "przypomnienie z przyciskiem dla pożyczkodawcy"
        await interaction.response.send_message(
            f"✅ Zaktualizowano zasady kar: **{fmt_pct(procent)}** po **{dni_karencji} dniach** od wypłaty ({mode})."
        )
        await self.bot.refresh_dashboard()

    @konfiguracja_group.command(name="kanal", description="Przypisz bieżący kanał jako kanał zarządzania długiem")
    async def konfiguracja_kanal(self, interaction: discord.Interaction) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message("Tylko pożyczkodawca może zmieniać konfigurację.", ephemeral=True)
            return
        if interaction.channel_id is None:
            await interaction.response.send_message("❌ Nie można rozpoznać kanału.", ephemeral=True)
            return
        await self.bot.db.set_setting("channel_id", str(interaction.channel_id))
        await interaction.response.send_message(
            f"✅ Ten kanał (<#{interaction.channel_id}>) został ustawiony jako kanał LichwaBot. "
            f"Użyj `/konfiguracja tablica`, aby przypiąć żywą tablicę długu."
        )

    @konfiguracja_group.command(name="pozyczkobiorca", description="Ustaw domyślnego pożyczkobiorcę do powiadomień")
    @app_commands.describe(uzytkownik="Użytkownik Discord (pożyczkobiorca)")
    async def konfiguracja_pozyczkobiorca(
        self,
        interaction: discord.Interaction,
        uzytkownik: discord.Member,
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message("Tylko pożyczkodawca może zmieniać konfigurację.", ephemeral=True)
            return
        await self.bot.db.set_setting("borrower_id", str(uzytkownik.id))
        await interaction.response.send_message(
            f"✅ Ustawiono domyślnego pożyczkobiorcę: {uzytkownik.mention}."
        )
        await self.bot.refresh_dashboard()

    @konfiguracja_group.command(name="wnioski", description="Włącz lub wyłącz możliwość składania wniosków (/wniosek)")
    @app_commands.describe(wlaczone="True = wnioski włączone, False = wnioski wyłączone")
    async def konfiguracja_wnioski(
        self,
        interaction: discord.Interaction,
        wlaczone: bool,
    ) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message("Tylko pożyczkodawca może zmieniać konfigurację.", ephemeral=True)
            return
        await self.bot.db.set_setting("requests_enabled", "1" if wlaczone else "0")
        status = "włączone ✅" if wlaczone else "wyłączone 🚫"
        await interaction.response.send_message(f"Składanie wniosków (`/wniosek`) zostało **{status}**.")

    @konfiguracja_group.command(name="tablica", description="Utwórz i przypnij żywą tablicę długu na tym kanale")
    async def konfiguracja_tablica(self, interaction: discord.Interaction) -> None:
        if not await self.bot.is_lender(interaction.user):
            await interaction.response.send_message("Tylko pożyczkodawca może utworzyć tablicę.", ephemeral=True)
            return
        if not isinstance(interaction.channel, discord.TextChannel):
            await interaction.response.send_message("❌ Ta komenda działa tylko na kanale tekstowym.", ephemeral=True)
            return

        await self.bot.db.set_setting("channel_id", str(interaction.channel.id))
        embed = await self.bot.build_current_dashboard()
        msg = await interaction.channel.send(embed=embed)
        try:
            await msg.pin(reason="LichwaBot — żywa tablica długu")
        except discord.Forbidden:
            pass

        await self.bot.db.set_setting("dashboard_message_id", str(msg.id))
        await interaction.response.send_message(
            "✅ Utworzono i przypięto żywą tablicę długu! Będzie aktualizować się automatycznie.",
            ephemeral=True,
        )


async def setup(bot: LichwaBot) -> None:
    await bot.add_cog(AdminCog(bot))
