import asyncio
import logging
import os

from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, InlineKeyboardMarkup, InlineKeyboardButton,
    MenuButtonWebApp, WebAppInfo
)
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
APP_BASE_URL = os.getenv("APP_BASE_URL", "").rstrip("/")
WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
bot = Bot(TOKEN) if TOKEN else None
dp = Dispatcher()

def app_keyboard():
    if not APP_BASE_URL.startswith("https://"):
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="🚀 Открыть FRAMEFLOW",
            web_app=WebAppInfo(url=APP_BASE_URL)
        )
    ]])

@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "Добро пожаловать в FRAMEFLOW! 🎬\n\n"
        "Превращай одну идею в историю из 10 сцен, "
        "получай промпты для изображений и анимации "
        "и сохраняй производственные пакеты.",
        reply_markup=app_keyboard()
    )

@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "FRAMEFLOW — AI-конвейер коротких видео.\n\n"
        "Нажми «Открыть FRAMEFLOW», чтобы создать проект."
    )

async def configure_webhook():
    if bot is None:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is required")
    if not APP_BASE_URL.startswith("https://"):
        raise RuntimeError("APP_BASE_URL must be a public HTTPS URL")
    if not (1 <= len(WEBHOOK_SECRET) <= 256) or not all(c.isalnum() or c in "_-" for c in WEBHOOK_SECRET):
        raise RuntimeError("Set TELEGRAM_WEBHOOK_SECRET (1-256 chars: A-Z, a-z, 0-9, _ or -)")
    await bot.set_webhook(
        url=f"{APP_BASE_URL}/telegram/webhook",
        secret_token=WEBHOOK_SECRET,
        allowed_updates=dp.resolve_used_update_types()
    )
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(
            text="FRAMEFLOW",
            web_app=WebAppInfo(url=APP_BASE_URL)
        )
    )
    logging.info("Telegram webhook configured: %s/telegram/webhook", APP_BASE_URL)

async def main():
    if bot is None:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN in .env")
    if not APP_BASE_URL.startswith("https://"):
        raise RuntimeError("APP_BASE_URL must be a public HTTPS URL")
    await bot.delete_webhook(drop_pending_updates=False)
    logging.info("Starting local Telegram polling")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
