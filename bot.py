import asyncio
import logging
import os
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.filters import Command
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
import pytz

from sheets import SheetsDB
from dialog import DialogManager
from harada import core as harada_core
from harada.store import HaradaStore
from harada.handlers import Harada, HELP as HARADA_HELP
from speech.store import SpeechStore
from speech.handlers import Speech
from speech.content import HELP as SPEECH_HELP

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = int(os.environ["CHAT_ID"])
TIMEZONE = os.environ.get("TIMEZONE", "Europe/Moscow").strip()
HABITS_TIME = os.environ.get("HABITS_TIME", "21:00").strip()  # вечерний чек-ин привычек
SPEECH_TIME = os.environ.get("SPEECH_TIME", "20:30").strip()  # вечерняя проверка речи
SPEECH_LANG = os.environ.get("SPEECH_LANG", "alt").strip()    # ru | en | alt (чередовать по дням)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
db = SheetsDB()
harada = Harada(HaradaStore(harada_core.load_grid(), db.spreadsheet), CHAT_ID, TIMEZONE)
speech = Speech(SpeechStore(db.spreadsheet), CHAT_ID, TIMEZONE, SPEECH_LANG)


async def after_ritual(bot, chat_id):
    """После ритуала: карточка дня из сетки, затем тренировка речи."""
    try:
        await harada.send_today(bot, chat_id)
    finally:
        await speech.send_card(bot, chat_id)


dialog = DialogManager(db, on_done=after_ritual)
dp.include_router(harada.router)
dp.include_router(speech.router)


@dp.message(Command("start"))
async def cmd_start(message: Message):
    await message.answer(
        "Привет! Я твой утренний ритуал-бот 🌅\n\n"
        "Каждый день в 7:00 я буду задавать тебе вопросы по 4 шагам:\n"
        "1️⃣ Анализ вчерашнего дня\n"
        "2️⃣ Выбор одного улучшения\n"
        "3️⃣ Напоминание о 30-минутной работе над улучшением\n"
        "4️⃣ План на сегодня\n\n"
        "Или начни прямо сейчас командой /ritual\n\n"
        + HARADA_HELP,
        parse_mode="Markdown",
    )
    await message.answer(SPEECH_HELP, parse_mode="HTML")


@dp.message(Command("ritual"))
async def cmd_ritual(message: Message):
    await dialog.start(bot, message.chat.id)


@dp.message(Command("history"))
async def cmd_history(message: Message):
    records = db.get_last_entries(7)
    if not records:
        await message.answer("Пока нет записей. Начни первый ритуал командой /ritual")
        return
    text = "📋 *Последние 7 дней:*\n\n"
    for r in records:
        text += f"📅 *{r['date']}*\n"
        text += f"✅ Хорошо: {r.get('good', '—')}\n"
        text += f"🔧 Улучшение: {r.get('improve', '—')}\n"
        text += f"🎯 Главные задачи: {r.get('tasks', '—')}\n\n"
    await message.answer(text, parse_mode="Markdown")


@dp.message(Command("stats"))
async def cmd_stats(message: Message):
    stats = db.get_stats()
    text = (
        f"📊 *Твоя статистика:*\n\n"
        f"🔥 Всего ритуалов: {stats['total']}\n"
        f"📅 Дней подряд: {stats['streak']}\n"
        f"🗓 Первый ритуал: {stats['first_date']}\n"
    )
    await message.answer(text, parse_mode="Markdown")


@dp.message(F.text & ~F.text.startswith("/"))
async def handle_text(message: Message):
    if await speech.handle_text(bot, message):  # ждали новые слова после «➕ Добавить слова»
        return
    await dialog.handle_answer(bot, message.chat.id, message.text)


async def scheduled_ritual():
    logger.info("Starting scheduled morning ritual")
    await dialog.start(bot, CHAT_ID)


async def main():
    scheduler = AsyncIOScheduler(timezone=pytz.timezone(TIMEZONE))
    scheduler.add_job(
        scheduled_ritual,
        CronTrigger(hour=7, minute=0, timezone=TIMEZONE),
    )
    harada.schedule(scheduler, bot, HABITS_TIME)
    speech.schedule(scheduler, bot, SPEECH_TIME)
    scheduler.start()
    logger.info(f"Scheduler started. Ritual 7:00, speech check {SPEECH_TIME}, habits {HABITS_TIME} {TIMEZONE}")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
