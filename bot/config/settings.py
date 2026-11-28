import os

from dotenv import load_dotenv


# читаем настройки из .env перед их проверкой
load_dotenv()

BOT_TOKEN = os.getenv("TOKEN") or os.getenv("BOT_TOKEN")
_admin_id = os.getenv("BOT_ADMIN_ID")
BOT_ADMIN_ID = int(_admin_id) if _admin_id else None

if not BOT_TOKEN:
    raise RuntimeError("TOKEN is not set. Copy .env.example to .env and add the token.")

if BOT_TOKEN == "your_telegram_bot_token":
    raise RuntimeError(
        "TOKEN is still a placeholder. "
        "Add the real Telegram bot token to .env."
    )
