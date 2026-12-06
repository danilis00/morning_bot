"""Тексты тренировки речи: блоки дня, темы для записи, каркасы недели."""
from __future__ import annotations

import datetime as dt

# Четыре ежедневных блока (~20–25 минут в сумме)
BLOCKS = [
    ("rec", "🎙", "Запись 2 минуты", "Голосовое на тему дня. Переслушай, посчитай паразиты."),
    ("retell", "🔁", "Пересказ 1 минута", "После подкаста или статьи: мысль, 2 аргумента, пример."),
    ("read", "📖", "Чтение вслух 10 минут", "Медленно, с паузами, чётко проговаривая окончания."),
    ("words", "🔤", "3 новых слова", "Выпиши 3 слова и употреби каждое сегодня."),
]
BLOCK_IDS = [b[0] for b in BLOCKS]

# Каркас меняется раз в неделю — всю неделю тренируешь одну схему
FRAMEWORKS = [
    ("Мысль → причина → пример → мысль",
     "Скажи главное, объясни почему, дай пример и повтори мысль одной фразой."),
    ("Проблема → что сделал → результат",
     "Как отчёт руководителю: что было не так, какие шаги, чем закончилось."),
    ("Пауза вместо паразита",
     "Тянет сказать «ну», «типа», «э-э» — замолчи на секунду. Тишина звучит увереннее."),
    ("Было → есть → будет",
     "Как было раньше, как сейчас, что будет дальше. Хорошо для рассказа о проекте."),
    ("Три пункта",
     "Начни с «есть три причины / три шага» и держи счёт до конца."),
]

TOPICS_RU = [
    "Что я сделал вчера и что из этого главное",
    "Почему мне понравился чёрный Porsche 911",
    "О чём мой арт-проект — объясни незнакомому человеку",
    "Как устроен мой рабочий день в здании",
    "Самая сложная задача на этой неделе и как я её решу",
    "Что такое Animatrix Studio и чем она полезна клиенту",
    "Последний подкаст или видео: главная мысль",
    "Почему город похож на природный фрактал",
    "Мой идеальный день через год",
    "Что я понял про деньги за последний месяц",
    "Как выбрать хорошего подрядчика",
    "Чему меня научила езда на мотоцикле",
    "Какую привычку я хочу закрепить и зачем",
    "Лучшее место в Лимассоле и почему",
    "Ошибка, из которой я вынес урок",
    "Как бы я объяснил ребёнку, чем занимается художник",
    "Что мне мешает и что я с этим делаю",
    "Книга, фильм или игра, которая на меня повлияла",
    "Как я представлюсь на выставке за 30 секунд",
    "Почему речь важна — и где она не главное",
    "Что я бы изменил в своём здании, будь у меня бюджет",
    "Человек, у которого я хочу учиться, и чему именно",
    "Как сделать хороший 3D-ассет для игры",
    "Мой план на выходные и почему именно так",
    "Новость недели и что я о ней думаю",
    "Как я принимаю решения, когда не уверен",
    "Что такое хорошая мастерская",
    "Чем я горжусь за последний месяц",
]

TOPICS_EN = [
    "What I did yesterday and what mattered most",
    "Introduce yourself to a new client in 60 seconds",
    "Explain your art project to a stranger",
    "Describe your job as a facilities manager",
    "What Animatrix Studio offers and why it matters",
    "The last podcast you listened to: the main idea",
    "A problem at work and how you solved it",
    "Your favourite place in Limassol",
    "A car or motorcycle you love and why",
    "Your plan for the next three months",
    "A mistake that taught you something",
    "How to choose a good contractor",
    "What makes a good workspace for an artist",
    "A habit you are building and why",
    "Pitch a website to a local business owner",
    "The best advice you have ever received",
    "How you make decisions when you are not sure",
    "Your perfect day one year from now",
    "What you would change in your city",
    "Something you learned this week",
]

REAL_PRACTICE_IDEAS = [
    "питч Animatrix Studio клиенту",
    "разговор с подрядчиком: чётко, по каркасу недели",
    "рассказ о своём арт-проекте знакомому",
    "встреча клуба Toastmasters в Лимассоле",
    "отчёт руководителю устно, без бумажки",
]

FILLER_CHOICES = [("0", 0), ("1", 1), ("2", 2), ("3", 3), ("4", 4), ("5", 5), ("6–8", 7), ("9+", 10)]
STUMBLE_CHOICES = [("0", 0), ("1", 1), ("2", 2), ("3+", 3)]
FILLERS_GOAL_PER_MIN = 2.0
RECORD_GOAL_SEC = 120


def lang_for(day: dt.date, mode: str) -> str:
    mode = (mode or "alt").strip().lower()
    if mode in ("ru", "en"):
        return mode
    return "ru" if day.toordinal() % 2 == 0 else "en"


def topic_for(day: dt.date, lang: str, shift: int = 0) -> str:
    topics = TOPICS_EN if lang == "en" else TOPICS_RU
    return topics[(day.toordinal() + shift) % len(topics)]


def framework_for(day: dt.date) -> tuple[str, str]:
    year, week, _ = day.isocalendar()
    return FRAMEWORKS[(year * 53 + week) % len(FRAMEWORKS)]


HELP = (
    "🗣 <b>Речь</b>\n"
    "/speech — тренировка дня: тема записи, каркас недели, 4 блока\n"
    "/words — добавить новые слова\n"
    "/speech_stats — прогресс: паразиты в минуту, серия, слова\n"
    "Голосовое или кружок — засчитаю запись и спрошу цифры."
)
