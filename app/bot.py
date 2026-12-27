import asyncio
import logging
import os
from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, MenuButtonWebApp, WebAppInfo
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO)
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
APP_BASE_URL = os.getenv("APP_BASE_URL", "").rstrip("/")
if not TOKEN:
    raise RuntimeError("Set TELEGRAM_BOT_TOKEN in .env")
if not APP_BASE_URL.startswith("https://"):
    raise RuntimeError("APP_BASE_URL must be a public HTTPS URL")

bot = Bot(TOKEN)
dp = Dispatcher()

def app_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🚀 Открыть FRAMEFLOW", web_app=WebAppInfo(url=APP_BASE_URL))
    ]])

@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "Добро пожаловать в FRAMEFLOW! 🎬\n\n"
        "Превращай одну идею в историю из 10 сцен, получай промпты "
        "для изображений и анимации и сохраняй производственные пакеты.",
        reply_markup=app_keyboard()
    )

@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer("FRAMEFLOW — AI-конвейер коротких видео.\n\nНажми «Открыть FRAMEFLOW», чтобы создать проект.")

async def main():
    await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="FRAMEFLOW", web_app=WebAppInfo(url=APP_BASE_URL)))
    logging.info("FRAMEFLOW bot started; Mini App URL: %s", APP_BASE_URL)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
