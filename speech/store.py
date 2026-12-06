"""Данные тренировки речи в той же Google-таблице (два новых листа).

speech_log   — date | lang | topic_shift | rec | retell | read | words | voice_file_id | voice_kind |
               voice_sec | fillers | stumbles | real_practice          (одна строка на день)
speech_words — date | word | used                                      (одна строка на слово)

Всё читается в память при старте и пишется сразу при каждом изменении.
Без таблицы работает только в памяти (для локальной проверки).
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import threading

log = logging.getLogger(__name__)

LOG_WS, WORDS_WS = "speech_log", "speech_words"
LOG_HEADER = ["date", "lang", "topic_shift", "rec", "retell", "read", "words", "voice_file_id", "voice_kind",
              "voice_sec", "fillers", "stumbles", "real_practice"]
WORDS_HEADER = ["date", "word", "used"]
FLAGS = ("rec", "retell", "read", "words")
INTS = ("topic_shift", "voice_sec", "fillers", "stumbles")


def _row_from_append(resp) -> int | None:
    """Номер строки из ответа append_row ('speech_log'!A5:M5 → 5)."""
    try:
        rng = resp["updates"]["updatedRange"]
        return int(re.search(r"![A-Z]+(\d+)", rng).group(1))
    except Exception:
        return None


class SpeechStore:
    def __init__(self, spreadsheet=None):
        self.ss = spreadsheet
        self.lock = threading.Lock()
        self.days: dict[str, dict] = {}
        self.words: list[dict] = []          # {"date", "word", "used", "row"}
        self._day_row: dict[str, int] = {}
        self.ws = {}
        if self.ss is not None:
            self._load()

    # ---------- листы ----------
    def _sheet(self, title: str, header: list[str], rows: int = 400):
        import gspread
        try:
            ws = self.ss.worksheet(title)
        except gspread.WorksheetNotFound:
            ws = self.ss.add_worksheet(title=title, rows=rows, cols=max(len(header), 5))
            ws.append_row(header)
        return ws

    @staticmethod
    def _parse(rec: dict) -> dict:
        out = dict(rec)
        for k in FLAGS:
            out[k] = str(rec.get(k, "")).strip() in ("1", "TRUE", "✓", "x")
        out["real_practice"] = str(rec.get("real_practice", "")).strip()
        for k in INTS:
            v = str(rec.get(k, "")).strip()
            out[k] = int(v) if v.lstrip("-").isdigit() else None
        out["topic_shift"] = out["topic_shift"] or 0
        return out

    def _load(self):
        ws = self.ws[LOG_WS] = self._sheet(LOG_WS, LOG_HEADER)
        values = ws.get_all_values()
        header = values[0] if values else LOG_HEADER
        for i, row in enumerate(values[1:], start=2):
            if not row or not row[0]:
                continue
            rec = {h: (row[j] if j < len(row) else "") for j, h in enumerate(header)}
            self.days[row[0]] = self._parse(rec)
            self._day_row[row[0]] = i

        ws = self.ws[WORDS_WS] = self._sheet(WORDS_WS, WORDS_HEADER, rows=1000)
        for i, row in enumerate(ws.get_all_values()[1:], start=2):
            if row and len(row) > 1 and row[1]:
                self.words.append({"date": row[0], "word": row[1],
                                   "used": len(row) > 2 and row[2].strip() == "1", "row": i})
        log.info("Speech: загружено дней %s, слов %s", len(self.days), len(self.words))

    # ---------- дни ----------
    def day(self, day: dt.date) -> dict:
        d = self.days.get(day.isoformat())
        if d:
            return dict(d)
        return self._parse({"date": day.isoformat()})

    def update_day(self, day: dt.date, **fields) -> dict:
        key = day.isoformat()
        with self.lock:
            d = self.days.get(key) or self._parse({"date": key})
            d.update(fields)
            self.days[key] = d
            if self.ss is not None:
                row = []
                for h in LOG_HEADER:
                    v = d.get(h)
                    if h in FLAGS:
                        row.append("1" if v else "")
                    else:
                        row.append("" if v is None else v)
                ws = self.ws[LOG_WS]
                if key in self._day_row:
                    r = self._day_row[key]
                    ws.update(range_name=f"A{r}", values=[row])
                else:
                    r = _row_from_append(ws.append_row(row)) or len(ws.get_all_values())
                    self._day_row[key] = r
            return dict(d)

    def days_between(self, start: dt.date, end: dt.date) -> list[dict]:
        out = []
        for key in sorted(self.days):
            day = dt.date.fromisoformat(key)
            if start <= day <= end:
                out.append(dict(self.days[key]) | {"day": day})
        return out

    # ---------- слова ----------
    def add_words(self, day: dt.date, words: list[str]) -> list[dict]:
        key = day.isoformat()
        added = []
        with self.lock:
            for w in words:
                item = {"date": key, "word": w, "used": False, "row": None}
                if self.ss is not None:
                    item["row"] = _row_from_append(self.ws[WORDS_WS].append_row([key, w, ""]))
                self.words.append(item)
                added.append(item)
        return added

    def words_for(self, day: dt.date) -> list[tuple[int, dict]]:
        key = day.isoformat()
        return [(i, w) for i, w in enumerate(self.words) if w["date"] == key]

    def toggle_word(self, idx: int) -> bool:
        with self.lock:
            w = self.words[idx]
            w["used"] = not w["used"]
            if self.ss is not None:
                r = w["row"]
                if r is None:   # строка неизвестна — найдём по дате и слову
                    for i, row in enumerate(self.ws[WORDS_WS].get_all_values()[1:], start=2):
                        if row[:2] == [w["date"], w["word"]]:
                            r = w["row"] = i
                            break
                if r:
                    self.ws[WORDS_WS].update(range_name=f"C{r}", values=[["1" if w["used"] else ""]])
            return w["used"]
