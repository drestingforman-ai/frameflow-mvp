import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, InlineKeyboardMarkup, InlineKeyboardButton,
    MenuButtonWebApp, WebAppInfo, PreCheckoutQuery
)
from sqlalchemy import select
from datetime import datetime, timedelta, timezone
from app.db import SessionLocal, Payment, Subscription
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


@dp.pre_checkout_query()
async def process_pre_checkout(query: PreCheckoutQuery):
    try:
        async with SessionLocal() as db:
            result = await db.execute(select(Payment).where(Payment.payload == query.invoice_payload))
            order = result.scalar_one_or_none()
            valid = bool(
                order
                and order.status == "pending"
                and order.owner_id == str(query.from_user.id)
                and order.amount == query.total_amount
                and order.currency == query.currency == "XTR"
            )
            if valid:
                created = order.created_at
                if created and created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                valid = bool(created and created > datetime.now(timezone.utc) - timedelta(minutes=30))
        await query.answer(ok=valid, error_message=None if valid else "Счёт устарел или не найден. Создай новый.")
    except Exception:
        logging.exception("Pre-checkout validation failed")
        await query.answer(ok=False, error_message="Не удалось проверить оплату. Попробуй ещё раз.")


@dp.message(F.successful_payment)
async def process_successful_payment(message: Message):
    payment_data = message.successful_payment
    try:
        async with SessionLocal() as db:
            result = await db.execute(select(Payment).where(Payment.payload == payment_data.invoice_payload))
            order = result.scalar_one_or_none()
            if not order:
                logging.error("Paid invoice has unknown payload: %s", payment_data.invoice_payload)
                await message.answer("Оплата получена, но заказ не найден. Напиши в поддержку FRAMEFLOW.")
                return
            if order.owner_id != str(message.from_user.id) or order.amount != payment_data.total_amount or order.currency != payment_data.currency or payment_data.currency != "XTR":
                logging.error("Successful payment validation mismatch for order %s", order.id)
                await message.answer("Не удалось автоматически подтвердить подписку. Напиши в поддержку FRAMEFLOW.")
                return
            if order.status == "paid" or order.telegram_payment_charge_id == payment_data.telegram_payment_charge_id:
                return
            duplicate = await db.execute(select(Payment).where(Payment.telegram_payment_charge_id == payment_data.telegram_payment_charge_id))
            if duplicate.scalar_one_or_none():
                return

            now = datetime.now(timezone.utc)
            subscription = await db.get(Subscription, order.owner_id)
            expires_at = subscription.expires_at if subscription else None
            if expires_at and expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            start_at = expires_at if expires_at and expires_at > now else now
            duration_days = int(os.getenv("PRO_DURATION_DAYS", "7"))
            if subscription is None:
                subscription = Subscription(owner_id=order.owner_id, plan="pro", expires_at=start_at + timedelta(days=duration_days))
                db.add(subscription)
            else:
                subscription.plan = "pro"
                subscription.expires_at = start_at + timedelta(days=duration_days)
            order.status = "paid"
            order.telegram_payment_charge_id = payment_data.telegram_payment_charge_id
            order.paid_at = now
            await db.commit()
        await message.answer("🎉 FRAMEFLOW PRO активирован на 7 дней! Лимит PRO обновлён до 50 генераций в месяц.")
    except Exception:
        logging.exception("Could not activate Pro subscription after successful payment")
        await message.answer("Оплата прошла, но активация задерживается. Напиши в поддержку FRAMEFLOW.")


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
