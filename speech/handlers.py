"""Telegram-часть тренировки речи: карточка дня, голосовые, слова, статистика, расписание."""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import logging
import time

import pytz
from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from apscheduler.triggers.cron import CronTrigger

from . import content as C
from .store import SpeechStore

log = logging.getLogger(__name__)

PENDING_TTL = 15 * 60  # сколько секунд ждём слова после нажатия «➕ Слова»
SPARK = "▁▂▃▄▅▆▇█"


def _mmss(sec: int | None) -> str:
    sec = int(sec or 0)
    return f"{sec // 60}:{sec % 60:02d}"


def _per_min(d: dict) -> float | None:
    if d.get("fillers") is None or not d.get("voice_sec"):
        return None
    return d["fillers"] / max(d["voice_sec"], 30) * 60


def _avg(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _fmt(x: float | None) -> str:
    return "—" if x is None else f"{x:.1f}".replace(".", ",")


class Speech:
    def __init__(self, store: SpeechStore, chat_id: int, tz: str, lang_mode: str = "alt"):
        self.store = store
        self.chat_id = chat_id
        self.tz = pytz.timezone(tz)
        self.lang_mode = lang_mode
        self.pending: dict[int, float] = {}   # chat_id -> время, когда начали ждать слова
        self.router = Router(name="speech")
        self._routes()

    # ---------- общее ----------
    def today(self) -> dt.date:
        return dt.datetime.now(self.tz).date()

    def plan(self, day: dt.date) -> dict:
        d = self.store.day(day)
        lang = C.lang_for(day, self.lang_mode)
        return {
            "lang": lang,
            "topic": C.topic_for(day, lang, d.get("topic_shift") or 0),
            "framework": C.framework_for(day),
            "day": d,
        }

    def done_count(self, d: dict) -> int:
        return sum(1 for b in C.BLOCK_IDS if d.get(b))

    def streak(self, day: dt.date) -> int:
        """Дней подряд с записью голоса (сегодня считается, если уже записал; иначе считаем со вчера)."""
        n, cur = 0, day
        if not self.store.day(cur).get("rec"):
            cur -= dt.timedelta(days=1)
        while self.store.day(cur).get("rec"):
            n += 1
            cur -= dt.timedelta(days=1)
        return n

    # ---------- карточка дня ----------
    def card_text(self, day: dt.date, title: str | None = None) -> str:
        p = self.plan(day)
        d = p["day"]
        fw_name, fw_text = p["framework"]
        lines = [
            f"🗣 <b>{html.escape(title or 'Речь')} · {day:%d.%m}</b> · язык дня: {p['lang'].upper()}",
            f"Тема записи: <i>{html.escape(p['topic'])}</i>",
            f"Каркас недели: <b>{html.escape(fw_name)}</b> — {html.escape(fw_text)}",
            "",
        ]
        words = self.store.words_for(day)
        for bid, icon, name, hint in C.BLOCKS:
            mark = "✅" if d.get(bid) else "⬜"
            extra = ""
            if bid == "rec" and d.get("voice_sec"):
                extra = f" — {_mmss(d['voice_sec'])}"
                if d.get("fillers") is not None:
                    extra += f" · паразитов {_fmt(_per_min(d))}/мин"
                if d.get("stumbles") is not None:
                    extra += f" · сбился {d['stumbles']}"
            if bid == "words":
                extra = (": " + ", ".join(html.escape(w["word"].split("—")[0].strip()) for _, w in words)) if words else ""
            lines.append(f"{mark} {icon} {name}{extra}")
            if not d.get(bid) and not (bid == "rec" and d.get("voice_sec")):
                lines.append(f"      <i>{html.escape(hint)}</i>")
        lines += ["", f"Сделано {self.done_count(d)} из 4 · серия записей: {self.streak(day)} дн.",
                  "Пришли голосовое или кружок — засчитаю запись."]
        return "\n".join(lines)

    def card_kb(self, day: dt.date) -> InlineKeyboardMarkup:
        d = self.store.day(day)
        ds = day.isoformat()

        def btn(bid: str, icon: str, name: str) -> InlineKeyboardButton:
            return InlineKeyboardButton(text=("✔︎ " if d.get(bid) else "") + f"{icon} {name}", callback_data=f"vk:{ds}:{bid}")

        return InlineKeyboardMarkup(inline_keyboard=[
            [btn("rec", "🎙", "Запись"), btn("retell", "🔁", "Пересказ")],
            [btn("read", "📖", "Чтение"), btn("words", "🔤", "Слова")],
            [InlineKeyboardButton(text="➕ Добавить слова", callback_data="vw:add"),
             InlineKeyboardButton(text="🔄 Другая тема", callback_data=f"vr:{ds}")],
            [InlineKeyboardButton(text="📊 Статистика", callback_data="vst")],
        ])

    async def send_card(self, bot: Bot, chat_id: int, title: str | None = None):
        day = self.today()
        await bot.send_message(chat_id, self.card_text(day, title), parse_mode="HTML", reply_markup=self.card_kb(day))

    # ---------- голос ----------
    async def on_voice(self, bot: Bot, chat_id: int, file_id: str, kind: str, sec: int):
        day = self.today()
        p = self.plan(day)
        await asyncio.to_thread(self.store.update_day, day, rec=True, voice_file_id=file_id, voice_kind=kind,
                                voice_sec=int(sec), fillers=None, stumbles=None, lang=p["lang"])
        note = ""
        if sec < 90:
            note = f"\nЦель — около 2 минут, сейчас {_mmss(sec)}. Засчитал, но в следующий раз говори дольше."
        await bot.send_message(
            chat_id,
            f"🎙 Записано {_mmss(sec)}.{note}\n\nПереслушай и посчитай слова-паразиты («ну», «типа», «как бы», «э-э»). Сколько?",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=t, callback_data=f"vf:{v}") for t, v in C.FILLER_CHOICES[:4]],
                [InlineKeyboardButton(text=t, callback_data=f"vf:{v}") for t, v in C.FILLER_CHOICES[4:]],
            ]),
        )

    async def on_fillers(self, day: dt.date, n: int) -> tuple[str, InlineKeyboardMarkup]:
        await asyncio.to_thread(self.store.update_day, day, fillers=n)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=t, callback_data=f"vs:{v}") for t, v in C.STUMBLE_CHOICES]])
        return f"Паразитов: {n}. А сколько раз сбился или потерял мысль?", kb

    async def on_stumbles(self, day: dt.date, n: int) -> str:
        d = await asyncio.to_thread(self.store.update_day, day, stumbles=n)
        pm = _per_min(d)
        week = self.store.days_between(day - dt.timedelta(days=7), day - dt.timedelta(days=1))
        prev = _avg([_per_min(x) for x in week])
        lines = [f"✅ Запись засчитана · {_mmss(d.get('voice_sec'))}",
                 f"Паразиты: {_fmt(pm)} в минуту (цель — меньше {_fmt(C.FILLERS_GOAL_PER_MIN)})",
                 f"Сбился: {n}"]
        if prev is not None and pm is not None:
            trend = "лучше 👍" if pm < prev else ("так же" if abs(pm - prev) < 0.05 else "хуже — следи за паузами")
            lines.append(f"Среднее за прошлые 7 дней: {_fmt(prev)}/мин — сегодня {trend}")
        lines.append(f"Сделано {self.done_count(d)} из 4. /speech — карточка дня")
        return "\n".join(lines)

    # ---------- слова ----------
    @staticmethod
    def parse_words(text: str) -> list[str]:
        parts = [x.strip() for x in text.replace(";", "\n").splitlines()]
        if len(parts) == 1 and "," in parts[0] and "—" not in parts[0] and " - " not in parts[0]:
            parts = [x.strip() for x in parts[0].split(",")]
        return [x[:200] for x in parts if x][:10]

    async def ask_words(self, bot: Bot, chat_id: int):
        self.pending[chat_id] = time.time()
        await bot.send_message(
            chat_id,
            "🔤 Пришли новые слова одним сообщением — каждое с новой строки.\n"
            "Можно со значением: <i>лаконичный — краткий и точный</i>\n"
            "Сегодня употреби каждое: в записи, в разговоре или в сообщении.",
            parse_mode="HTML",
        )

    async def handle_text(self, bot: Bot, message: Message) -> bool:
        """Вызывается из общего текстового хендлера. True — сообщение забрали слова."""
        chat_id = message.chat.id
        started = self.pending.get(chat_id)
        if not started:
            return False
        self.pending.pop(chat_id, None)
        if time.time() - started > PENDING_TTL:
            return False
        words = self.parse_words(message.text or "")
        if not words:
            await message.answer("Не нашёл слов. Нажми «➕ Добавить слова» ещё раз.")
            return True
        day = self.today()
        await asyncio.to_thread(self.store.add_words, day, words)
        total = len(self.store.words_for(day))
        if total >= 3 and not self.store.day(day).get("words"):
            await asyncio.to_thread(self.store.update_day, day, words=True, lang=self.plan(day)["lang"])
        await message.answer(
            f"Записал {len(words)} шт. Сегодня всего {total}. Вечером спрошу, какие употребил.\n/speech — карточка дня")
        return True

    def words_kb(self, day: dt.date) -> InlineKeyboardMarkup:
        rows = []
        for i, w in self.store.words_for(day):
            label = w["word"] if len(w["word"]) <= 36 else w["word"][:35] + "…"
            rows.append([InlineKeyboardButton(text=("✅ " if w["used"] else "⬜ ") + label, callback_data=f"vu:{i}")])
        rows.append([InlineKeyboardButton(text="Готово", callback_data="vux")])
        return InlineKeyboardMarkup(inline_keyboard=rows)

    def words_text(self, day: dt.date) -> str:
        ws = self.store.words_for(day)
        used = sum(1 for _, w in ws if w["used"])
        return f"🔤 Какие слова сегодня употребил? {used} из {len(ws)}"

    # ---------- статистика ----------
    def stats_text(self, day: dt.date) -> str:
        days = self.store.days_between(day - dt.timedelta(days=13), day)
        by = {x["day"]: x for x in days}
        series = []
        for i in range(14):
            d = by.get(day - dt.timedelta(days=13 - i))
            series.append(_per_min(d) if d else None)
        vals = [x for x in series if x is not None]
        hi = max(vals) if vals else 1
        spark = "".join(" " if x is None else SPARK[min(7, int(x / hi * 7)) if hi else 0] for x in series)
        this_w = _avg(series[7:])
        last_w = _avg(series[:7])
        last30 = self.store.days_between(day - dt.timedelta(days=29), day)
        rec_days = sum(1 for x in last30 if x.get("rec"))
        full_days = sum(1 for x in last30 if self.done_count(x) == 4)
        minutes = sum((x.get("voice_sec") or 0) for x in last30) / 60
        words = [w for w in self.store.words if dt.date.fromisoformat(w["date"]) >= day - dt.timedelta(days=29)]
        used = sum(1 for w in words if w["used"])
        return "\n".join([
            "📊 <b>Речь · прогресс</b>",
            f"Паразиты в минуту, 14 дней: <code>{spark}</code>",
            f"Эта неделя: {_fmt(this_w)}/мин · прошлая: {_fmt(last_w)}/мин · цель &lt; {_fmt(C.FILLERS_GOAL_PER_MIN)}",
            "",
            f"За 30 дней: записей {rec_days}, полных дней (4 из 4) {full_days}, голоса {minutes:.0f} мин",
            f"Слов добавлено {len(words)}, употреблено {used}",
            f"Серия записей: {self.streak(day)} дн.",
        ])

    # ---------- расписание ----------
    async def evening_job(self, bot: Bot):
        day = self.today()
        d = self.store.day(day)
        if self.done_count(d) < 4:
            await bot.send_message(self.chat_id, self.card_text(day, "Вечерняя проверка речи"),
                                   parse_mode="HTML", reply_markup=self.card_kb(day))
        if self.store.words_for(day):
            await bot.send_message(self.chat_id, self.words_text(day), reply_markup=self.words_kb(day))

    async def weekly_job(self, bot: Bot):
        """Воскресенье: реальная практика недели + отчёт."""
        day = self.today()
        if day.weekday() != 6:
            return
        week = self.store.days_between(day - dt.timedelta(days=6), day)
        prev = self.store.days_between(day - dt.timedelta(days=13), day - dt.timedelta(days=7))
        rec = sum(1 for x in week if x.get("rec"))
        full = sum(1 for x in week if self.done_count(x) == 4)
        mins = sum((x.get("voice_sec") or 0) for x in week) / 60
        now_pm, prev_pm = _avg([_per_min(x) for x in week]), _avg([_per_min(x) for x in prev])
        fw_next = C.framework_for(day + dt.timedelta(days=1))
        ideas = "\n".join(f"• {x}" for x in C.REAL_PRACTICE_IDEAS)
        text = (
            "🗓 <b>Речь · итог недели</b>\n"
            f"Записей: {rec} из 7 · полных дней: {full} · голоса: {mins:.0f} мин\n"
            f"Паразиты: {_fmt(now_pm)}/мин (прошлая неделя {_fmt(prev_pm)})\n\n"
            "📤 Перешли одну запись этой недели Claude — разберу паразиты, повторы, структуру и словарь.\n\n"
            f"Каркас следующей недели: <b>{html.escape(fw_next[0])}</b>\n\n"
            "Была ли на этой неделе реальная ситуация, где ты специально говорил лучше обычного?\n"
            f"{ideas}"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Была", callback_data=f"vp:{day.isoformat()}:1"),
            InlineKeyboardButton(text="Не было", callback_data=f"vp:{day.isoformat()}:0"),
        ]])
        await bot.send_message(self.chat_id, text, parse_mode="HTML", reply_markup=kb)

    async def monthly_job(self, bot: Bot):
        """27-го: первая и последняя запись месяца — послушать разницу."""
        day = self.today()
        if day.day != 27:
            return
        start = (day.replace(day=1) - dt.timedelta(days=1)).replace(day=28)
        voiced = [x for x in self.store.days_between(start, day) if x.get("voice_file_id")]
        if len(voiced) < 2:
            return
        first, last = voiced[0], voiced[-1]
        await bot.send_message(
            self.chat_id,
            f"🎧 <b>Месяц речи</b> · {start:%d.%m} – {day:%d.%m}\n"
            f"Записей: {len(voiced)}. Послушай первую и последнюю — разница слышна лучше любых цифр.\n"
            f"Первая {first['day']:%d.%m}: паразиты {_fmt(_per_min(first))}/мин · "
            f"последняя {last['day']:%d.%m}: {_fmt(_per_min(last))}/мин",
            parse_mode="HTML",
        )
        for x in (first, last):
            try:
                if x.get("voice_kind") == "video_note":
                    await bot.send_video_note(self.chat_id, x["voice_file_id"])
                else:
                    await bot.send_voice(self.chat_id, x["voice_file_id"], caption=f"{x['day']:%d.%m}")
            except Exception:
                log.exception("Speech: не удалось отправить запись %s", x["day"])

    def schedule(self, scheduler, bot: Bot, evening: str = "20:30"):
        hh, mm = (int(x) for x in evening.split(":"))
        base = dt.datetime(2000, 1, 1, hh, mm)
        weekly, monthly = base + dt.timedelta(minutes=10), base + dt.timedelta(minutes=20)
        scheduler.add_job(self.evening_job, CronTrigger(hour=hh, minute=mm, timezone=self.tz), args=[bot], id="speech_evening")
        scheduler.add_job(self.weekly_job, CronTrigger(day_of_week="sun", hour=weekly.hour, minute=weekly.minute, timezone=self.tz),
                          args=[bot], id="speech_weekly")
        scheduler.add_job(self.monthly_job, CronTrigger(day=27, hour=monthly.hour, minute=monthly.minute, timezone=self.tz),
                          args=[bot], id="speech_monthly")

    # ---------- маршруты ----------
    def _routes(self):
        r = self.router
        own = F.chat.id == self.chat_id
        own_cb = F.message.chat.id == self.chat_id

        @r.message(Command("speech"), own)
        async def _speech(m: Message, bot: Bot):
            await self.send_card(bot, m.chat.id)

        @r.message(Command("words"), own)
        async def _words(m: Message, bot: Bot):
            await self.ask_words(bot, m.chat.id)

        @r.message(Command("speech_stats"), own)
        async def _stats(m: Message):
            await m.answer(self.stats_text(self.today()), parse_mode="HTML")

        @r.message(Command("speech_help"), own)
        async def _help(m: Message):
            await m.answer(C.HELP, parse_mode="HTML")

        @r.message(F.voice, own)
        async def _voice(m: Message, bot: Bot):
            await self.on_voice(bot, m.chat.id, m.voice.file_id, "voice", m.voice.duration or 0)

        @r.message(F.video_note, own)
        async def _video_note(m: Message, bot: Bot):
            await self.on_voice(bot, m.chat.id, m.video_note.file_id, "video_note", m.video_note.duration or 0)

        @r.callback_query(F.data.startswith("vk:"), own_cb)
        async def _toggle(c: CallbackQuery):
            _, ds, bid = c.data.split(":")
            day = dt.date.fromisoformat(ds)
            d = self.store.day(day)
            await asyncio.to_thread(self.store.update_day, day, **{bid: not d.get(bid)}, lang=self.plan(day)["lang"])
            await c.message.edit_text(self.card_text(day), parse_mode="HTML", reply_markup=self.card_kb(day))
            await c.answer("Отмечено ✅" if not d.get(bid) else "Снято")

        @r.callback_query(F.data.startswith("vr:"), own_cb)
        async def _reroll(c: CallbackQuery):
            day = dt.date.fromisoformat(c.data[3:])
            shift = (self.store.day(day).get("topic_shift") or 0) + 1
            await asyncio.to_thread(self.store.update_day, day, topic_shift=shift)
            await c.message.edit_text(self.card_text(day), parse_mode="HTML", reply_markup=self.card_kb(day))
            await c.answer("Новая тема")

        @r.callback_query(F.data == "vw:add", own_cb)
        async def _add_words(c: CallbackQuery, bot: Bot):
            await self.ask_words(bot, c.message.chat.id)
            await c.answer()

        @r.callback_query(F.data == "vst", own_cb)
        async def _stats_cb(c: CallbackQuery):
            await c.message.answer(self.stats_text(self.today()), parse_mode="HTML")
            await c.answer()

        @r.callback_query(F.data.startswith("vf:"), own_cb)
        async def _fillers(c: CallbackQuery):
            text, kb = await self.on_fillers(self.today(), int(c.data[3:]))
            await c.message.edit_text(text, reply_markup=kb)
            await c.answer()

        @r.callback_query(F.data.startswith("vs:"), own_cb)
        async def _stumbles(c: CallbackQuery):
            text = await self.on_stumbles(self.today(), int(c.data[3:]))
            await c.message.edit_text(text)
            await c.answer()

        @r.callback_query(F.data.startswith("vu:"), own_cb)
        async def _word_used(c: CallbackQuery):
            idx = int(c.data[3:])
            if idx >= len(self.store.words):
                await c.answer("Слово не найдено")
                return
            day = dt.date.fromisoformat(self.store.words[idx]["date"])
            on = await asyncio.to_thread(self.store.toggle_word, idx)
            await c.message.edit_text(self.words_text(day), reply_markup=self.words_kb(day))
            await c.answer("✅" if on else "снято")

        @r.callback_query(F.data == "vux", own_cb)
        async def _words_done(c: CallbackQuery):
            await c.message.edit_reply_markup(reply_markup=None)
            await c.answer("Сохранено")

        @r.callback_query(F.data.startswith("vp:"), own_cb)
        async def _practice(c: CallbackQuery):
            _, ds, v = c.data.split(":")
            day = dt.date.fromisoformat(ds)
            await asyncio.to_thread(self.store.update_day, day, real_practice="1" if v == "1" else "0")
            await c.message.edit_reply_markup(reply_markup=None)
            await c.message.answer("Записал 👊 Продолжай — реальные разговоры дают больше всего." if v == "1"
                                   else "Ок. На следующей неделе выбери одну ситуацию заранее и подготовься по каркасу.")
            await c.answer()
