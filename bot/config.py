"""Environment configuration for LichwaBot."""

from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from dotenv import load_dotenv


def _optional_int(value: str | None) -> int | None:
    if value is None or value.strip() == "":
        return None
    return int(value.strip())


@dataclass(frozen=True)
class BotConfig:
    discord_token: str
    guild_id: int | None
    lender_user_id: int | None
    borrower_user_id: int | None
    loan_channel_id: int | None
    db_path: str
    timezone_name: str
    daily_check_hour: int

    @property
    def timezone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone_name)

    @classmethod
    def from_env(cls) -> BotConfig:
        load_dotenv()
        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token:
            raise ValueError("Missing required environment variable: DISCORD_TOKEN")

        daily_hour = int(os.getenv("DAILY_CHECK_HOUR", "10").strip() or "10")
        if not 0 <= daily_hour <= 23:
            raise ValueError("DAILY_CHECK_HOUR must be between 0 and 23")

        tz_name = os.getenv("TIMEZONE", "Europe/Warsaw").strip() or "Europe/Warsaw"
        # Validate timezone eagerly
        ZoneInfo(tz_name)

        return cls(
            discord_token=token,
            guild_id=_optional_int(os.getenv("GUILD_ID")),
            lender_user_id=_optional_int(os.getenv("LENDER_USER_ID")),
            borrower_user_id=_optional_int(os.getenv("BORROWER_USER_ID")),
            loan_channel_id=_optional_int(os.getenv("LOAN_CHANNEL_ID")),
            db_path=os.getenv("DB_PATH", "/app/data/lichwa.db").strip() or "/app/data/lichwa.db",
            timezone_name=tz_name,
            daily_check_hour=daily_hour,
        )
