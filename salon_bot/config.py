"""Settings read from the environment (.env) and logging setup."""

import logging
import os

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
_owner = (os.getenv("OWNER_ID") or "").strip()
OWNER_ID = int(_owner) if _owner.isdigit() else 0


def check():
    """Stop with a clear message when .env is missing something."""
    missing = [name for name, ok in (("BOT_TOKEN", BOT_TOKEN), ("OWNER_ID", OWNER_ID)) if not ok]
    if missing:
        raise SystemExit(
            "Missing in .env: " + ", ".join(missing) + ". Copy .env.example to .env and fill it in."
        )


def setup_logging():
    logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
    # httpx logs every request URL, and the URL contains the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
