import asyncio
import logging
import os
import sqlite3
from datetime import date, datetime, timedelta

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message
from apscheduler.schedulers.asyncio import AsyncIOScheduler

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("Не найден BOT_TOKEN. Задай переменную окружения BOT_TOKEN.")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
scheduler = AsyncIOScheduler()

DB_PATH = "habits.db"


def db_connect():
    return sqlite3.connect(DB_PATH)


def init_db():
    conn = db_connect()
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS habits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS checkins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            habit_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            FOREIGN KEY (habit_id) REFERENCES habits(id),
            UNIQUE(habit_id, date)
        )
        """
    )
    conn.commit()
    conn.close()


def get_habit(user_id: int, name: str):
    conn = db_connect()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, name FROM habits WHERE user_id = ? AND name = ?",
        (user_id, name),
    )
    row = cur.fetchone()
    conn.close()
    return row


def add_habit(user_id: int, name: str):
    conn = db_connect()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO habits (user_id, name, created_at) VALUES (?, ?, ?)",
        (user_id, name, datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def list_habits(user_id: int):
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("SELECT id, name FROM habits WHERE user_id = ?", (user_id,))
    rows = cur.fetchall()
    conn.close()
    return rows


def delete_habit(user_id: int, name: str):
    habit = get_habit(user_id, name)
    if not habit:
        return False
    habit_id = habit[0]
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("DELETE FROM checkins WHERE habit_id = ?", (habit_id,))
    cur.execute("DELETE FROM habits WHERE id = ?", (habit_id,))
    conn.commit()
    conn.close()
    return True


def checkin(habit_id: int, day: str):
    conn = db_connect()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO checkins (habit_id, date) VALUES (?, ?)",
            (habit_id, day),
        )
        conn.commit()
        result = True
    except sqlite3.IntegrityError:
        result = False  # уже отмечено сегодня
    conn.close()
    return result


def get_checkin_dates(habit_id: int):
    conn = db_connect()
    cur = conn.cursor()
    cur.execute(
        "SELECT date FROM checkins WHERE habit_id = ? ORDER BY date DESC",
        (habit_id,),
    )
    rows = [r[0] for r in cur.fetchall()]
    conn.close()
    return rows


def calc_streak(habit_id: int) -> int:
    dates = get_checkin_dates(habit_id)
    if not dates:
        return 0
    dates_set = set(dates)
    streak = 0
    current = date.today()
    # если сегодня ещё не отмечено, стрик считаем от вчера
    if current.isoformat() not in dates_set:
        current = current - timedelta(days=1)
    while current.isoformat() in dates_set:
        streak += 1
        current = current - timedelta(days=1)
    return streak


@dp.message(Command("start"))
async def cmd_start(message: Message):
    await message.answer(
        "Привет! Я бот-трекер привычек.\n\n"
        "Команды:\n"
        "/addhabit название — добавить привычку\n"
        "/done название — отметить выполнение сегодня\n"
        "/habits — список привычек и стрики\n"
        "/delhabit название — удалить привычку\n"
        "/remind ЧЧ:ММ — ежедневное напоминание всем привычкам\n"
    )


@dp.message(Command("addhabit"))
async def cmd_addhabit(message: Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Использование: /addhabit название\nНапример: /addhabit вода")
        return
    name = parts[1].strip()
    if get_habit(message.from_user.id, name):
        await message.answer(f"Привычка «{name}» уже есть.")
        return
    add_habit(message.from_user.id, name)
    await message.answer(f"Добавил привычку «{name}». Отмечай через /done {name}")


@dp.message(Command("done"))
async def cmd_done(message: Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Использование: /done название\nНапример: /done вода")
        return
    name = parts[1].strip()
    habit = get_habit(message.from_user.id, name)
    if not habit:
        await message.answer(f"Не нашёл привычку «{name}». Сначала добавь через /addhabit")
        return
    habit_id = habit[0]
    today = date.today().isoformat()
    success = checkin(habit_id, today)
    if success:
        streak = calc_streak(habit_id)
        await message.answer(f"Отметил «{name}» на сегодня! 🔥 Стрик: {streak} дн.")
    else:
        await message.answer(f"«{name}» уже отмечена сегодня.")


@dp.message(Command("habits"))
async def cmd_habits(message: Message):
    habits = list_habits(message.from_user.id)
    if not habits:
        await message.answer("У тебя пока нет привычек. Добавь через /addhabit название")
        return
    lines = []
    for habit_id, name in habits:
        streak = calc_streak(habit_id)
        lines.append(f"• {name} — стрик {streak} дн.")
    await message.answer("Твои привычки:\n" + "\n".join(lines))


@dp.message(Command("delhabit"))
async def cmd_delhabit(message: Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Использование: /delhabit название")
        return
    name = parts[1].strip()
    if delete_habit(message.from_user.id, name):
        await message.answer(f"Удалил привычку «{name}».")
    else:
        await message.answer(f"Не нашёл привычку «{name}».")


async def send_daily_reminder():
    conn = db_connect()
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT user_id FROM habits")
    users = [r[0] for r in cur.fetchall()]
    conn.close()
    for user_id in users:
        try:
            await bot.send_message(
                user_id,
                "⏰ Не забудь отметить свои привычки сегодня! /habits",
            )
        except Exception as e:
            logging.warning(f"Не удалось отправить напоминание {user_id}: {e}")


@dp.message(Command("remind"))
async def cmd_remind(message: Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or ":" not in parts[1]:
        await message.answer("Использование: /remind ЧЧ:ММ\nНапример: /remind 21:00")
        return
    try:
        hour, minute = map(int, parts[1].strip().split(":"))
    except ValueError:
        await message.answer("Неверный формат. Пример: /remind 21:00")
        return

    # убираем старую задачу напоминания, если была, и ставим новую
    for job in scheduler.get_jobs():
        if job.id == "daily_reminder":
            job.remove()
    scheduler.add_job(
        send_daily_reminder,
        "cron",
        hour=hour,
        minute=minute,
        id="daily_reminder",
    )
    await message.answer(f"Готово! Буду напоминать каждый день в {hour:02d}:{minute:02d}")


async def main():
    init_db()
    scheduler.start()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
