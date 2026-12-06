"""Main entry point for LichwaBot."""

from __future__ import annotations

import logging
from datetime import date, datetime

import discord
from discord.ext import commands

from bot.calculator import days_since_payday, lookup_rate
from bot.config import BotConfig
from bot.database import Database
from bot.formatting import build_dashboard_embed

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("lichwabot")

COGS = [
    "bot.cogs.loans",
    "bot.cogs.info",
    "bot.cogs.admin",
    "bot.cogs.scheduler",
]


class LichwaBot(commands.Bot):
    def __init__(self, config: BotConfig) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)
        self.config = config
        self.db = Database(config.db_path)

    def today(self) -> date:
        return datetime.now(self.config.timezone).date()

    async def is_lender(self, user: discord.abc.User) -> bool:
        """Check whether the user is the configured lender or a guild administrator."""
        lender_id = await self.db.get_setting("lender_id")
        if lender_id and str(user.id) == lender_id:
            return True
        if self.config.lender_user_id and user.id == self.config.lender_user_id:
            return True
        if isinstance(user, discord.Member) and user.guild_permissions.administrator:
            return True
        return False

    async def get_configured_channel(self) -> discord.TextChannel | None:
        channel_id_str = await self.db.get_setting("channel_id")
        if not channel_id_str:
            return None
        channel_id = int(channel_id_str)
        channel = self.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self.fetch_channel(channel_id)
            except discord.DiscordException:
                return None
        return channel if isinstance(channel, discord.TextChannel) else None

    async def build_current_dashboard(self) -> discord.Embed:
        settings = await self.db.get_all_settings()
        payday_day = int(settings.get("payday_day", "10"))
        grace_days = int(settings.get("grace_days", "7"))
        penalty_rate = float(settings.get("penalty_rate", "15.0"))
        currency = settings.get("currency", "zł")
        borrower_id = settings.get("borrower_id") or None

        rates = await self.db.get_interest_rates()
        today = self.today()
        today_day = days_since_payday(today, payday_day, max_day=max(rates.keys()))
        today_rate = lookup_rate(rates, today_day)

        summary = await self.db.get_debt_summary()
        active_loans = await self.db.list_loans(status="ACTIVE", limit=50, oldest_first=True)

        return build_dashboard_embed(
            summary=summary,
            active_loans=active_loans,
            today=today,
            today_day=today_day,
            today_rate=today_rate,
            payday_day=payday_day,
            grace_days=grace_days,
            penalty_rate=penalty_rate,
            currency=currency,
            borrower_id=borrower_id,
        )

    async def refresh_dashboard(self) -> bool:
        """Update the pinned live dashboard message if configured."""
        channel = await self.get_configured_channel()
        msg_id_str = await self.db.get_setting("dashboard_message_id")
        if channel is None or not msg_id_str:
            return False

        try:
            msg = await channel.fetch_message(int(msg_id_str))
            embed = await self.build_current_dashboard()
            await msg.edit(embed=embed)
            return True
        except discord.NotFound:
            logger.warning("Dashboard message %s was deleted; clearing setting.", msg_id_str)
            await self.db.set_setting("dashboard_message_id", "")
            return False
        except discord.DiscordException as exc:
            logger.error("Failed to refresh dashboard: %s", exc)
            return False

    async def setup_hook(self) -> None:
        await self.db.connect()
        await self.db.seed_env_defaults(
            lender_id=self.config.lender_user_id,
            borrower_id=self.config.borrower_user_id,
            channel_id=self.config.loan_channel_id,
        )

        for ext in COGS:
            await self.load_extension(ext)
            logger.info("Loaded extension: %s", ext)

        if self.config.guild_id:
            guild = discord.Object(id=self.config.guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            logger.info("Synced %d slash commands to guild %s", len(synced), self.config.guild_id)
        else:
            synced = await self.tree.sync()
            logger.info("Synced %d global slash commands", len(synced))

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (ID: %s)", self.user, self.user.id if self.user else "?")
        await self.refresh_dashboard()

    async def close(self) -> None:
        await self.db.close()
        await super().close()


def main() -> None:
    config = BotConfig.from_env()
    bot = LichwaBot(config)
    bot.run(config.discord_token, log_handler=None)


if __name__ == "__main__":
    main()
