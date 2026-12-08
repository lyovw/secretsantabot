"""
Secret Elves — anonymous Telegram chat for a fixed group of 7.

Everyone talks to the bot in a private chat. On joining, each person picks a
language (Armenian / Russian / English) and a secret name (typed, or picked from
fun ideas). Every message they send is passed on to the other members under that
name, so nobody knows who is who. Names can be changed any time, silently.

What is stored:
  • Message text, photos, etc. are never written to disk or to the logs.
  • The small table used to thread replies lives only in memory, holds message
    numbers (no content), and disappears whenever the bot restarts.
  • The member list (Telegram user id, secret name, color dot, language) is saved in the
    database so the bot can deliver messages.
  • identity_log.csv on the same volume records every secret-name choice and
    change: UTC time, Telegram id, Telegram name and @username, old and new
    secret name.
  • anonymous_log.csv records every 🕶 anonymous message: UTC time, Telegram
    id, Telegram name and @username, secret name at the time, message type and
    its text or caption.
  • Both are also printed to the console (Railway → Deploy Logs).
  Only the operator can read these; members never see them.

The chat closes to newcomers once MAX_MEMBERS people (default 7) have joined.

Run:  BOT_TOKEN=123:abc python bot.py
"""

import asyncio
import csv
import html
import itertools
import logging
import os
import random
import sqlite3
from collections import OrderedDict
from datetime import datetime, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    ReplyParameters,
)

# ───────────────────────────── config ─────────────────────────────

TOKEN = os.environ["BOT_TOKEN"]
DB_PATH = os.environ.get("DB_PATH", "elves.db")
CHAT_TITLE = os.environ.get("CHAT_TITLE", "Secret Elves")
MAX_MEMBERS = int(os.environ.get("MAX_MEMBERS", "7"))
_DATA_DIR = os.path.dirname(os.path.abspath(DB_PATH))
IDENTITY_LOG = os.environ.get("IDENTITY_LOG", os.path.join(_DATA_DIR, "identity_log.csv"))
ANON_LOG = os.environ.get("ANON_LOG", os.path.join(_DATA_DIR, "anonymous_log.csv"))
NAME_MIN, NAME_MAX = 2, 24
REPLY_MEMORY = 3000          # how many recent messages can be replied to (in memory only)

# The console shows start-up info, errors and the operator logs (name changes, anonymous messages).
logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("elves")
log.setLevel(logging.INFO)

# Colored dot shown before each secret name. Given at random when someone joins and
# changed to a new random one on every rename, so a color never links old and new names.
DOTS = ["🔴", "🟠", "🟡", "🟢", "🔵", "🟣", "🟤", "⚫", "⚪"]

# Fun name ideas people can tap instead of typing (they can always type their own)
IDEAS = {
    "en": ["Disco Pickle", "Captain Sprinkles", "Glitter Yeti", "Rainbow Noodle", "Turbo Penguin",
           "Cosmic Cupcake", "Mango Ninja", "Professor Fluff", "Jelly Dragon", "Neon Walrus",
           "Lady Marshmallow", "Sir Wobbles", "Bubblegum Bandit", "Lava Llama", "Cotton Candy Cat",
           "Space Dumpling", "Funky Flamingo", "Velvet Raccoon"],
    "ru": ["Диско-Огурчик", "Капитан Пончик", "Блестящий Йети", "Радужная Лапша", "Турбо-Пингвин",
           "Космический Кекс", "Манго-Ниндзя", "Профессор Пушистик", "Мармеладный Дракон",
           "Неоновый Морж", "Леди Зефирка", "Сэр Пельмешек", "Жвачный Бандит", "Лавовая Лама",
           "Сахарная Вата", "Фанки Фламинго", "Бархатный Енот", "Шоколадный Ёжик"],
    "hy": ["Դիսկո Վարունգ", "Կապիտան Բլիթ", "Փայլփլուն Յետի", "Տուրբո Պինգվին",
           "Տիեզերական Կեքս", "Մանգո Նինձյա", "Պրոֆեսոր Փափլիկ", "Շոկոլադե Վիշապ",
           "Նեոնային Ծովափիղ", "Տիկին Մարշմելոու", "Պարոն Խինկալի", "Ծիածան Ձագուկ",
           "Լավային Լամա", "Շաքարե Կատու", "Ֆանկի Ֆլամինգո", "Թավշյա Ջրարջ",
           "Տիեզերական Դոլմա", "Ժելե Ոզնի"],
}

# ───────────────────────────── translations ─────────────────────────────

LANGS = {"hy": "🇦🇲 Հայերեն", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}

T = {
    "en": {
        "intro": "❄️ ✨ 🎄 ✨ ❄️\n\n<b>Welcome to {title}!</b>\n\n"
                 "{max} friends. {max} secret names. One cozy chat where nobody knows who's who. 🤫\n\n"
                 "🎭 Pick a fun secret name — change it whenever you like\n"
                 "💬 Chat, joke, send photos and voice messages\n"
                 "🤫 Other members won't know it's you\n\n"
                 "Time to put on your disguise! 👇",
        "ask_name": "✍️ <b>Choose your secret name</b>\n\nThis is how everyone in the chat will see you. "
                    "Type it below ({min}–{max} characters) or tap 💡 for ideas.",
        "ideas": "💡 Tap a name you like — or just type your own:",
        "name_len": "The name must be {min}–{max} characters. Try again.",
        "name_taken": "Someone already has that name 😬 Try another one.",
        "done": "🎄 <b>All set!</b> You are {plate}\n\n"
                "Everything you send me goes to the other members under your secret name. "
                "Swipe a message to the left to reply to it.",
        "full": "😔 Sorry, all {max} seats are taken — the chat is full.",
        "joined": "✨ A new member joined the chat · {count}/{max}",
        "complete": "🎉 All {max} seats are filled — the chat is complete!",
        "menu": "🎄 <b>{title}</b>\n\nYou are {plate}\n👥 Members: {count}/{max}",
        "help": "❓ <b>How it works</b>\n\n"
                "• Everything you send me — text, photos, voice messages, stickers — goes to all "
                "other members under your secret name.\n"
                "• None of the members know who you are.\n"
                "• Swipe a message to the left to reply; everyone sees the reply in the right place.\n"
                "• Change your secret name any time from ☰ Menu — nobody is told.\n"
                "• Tap 🕶 to send a message with no name at all.",
        "anon_prompt": "🕶 <b>Anonymous message</b>\n\nSend your next message — text, photo, voice, "
                       "anything. It will be delivered with <b>no name</b> at all.",
        "anon_sent": "🕶 Sent anonymously.",
        "anon_label": "Anonymous",
        "b_anon": "🕶 Anonymous message",
        "rename": "✏️ Type your new name ({min}–{max} characters) or tap 💡 for ideas.\n\n"
                  "🤫 Others won't be told — and you'll get a new color too.",
        "lang_pick": "🌐 Choose your language:",
        "alone": "🦗 You're the only one here so far — share the bot link with your friends!",
        "no_polls": "Polls can't be passed on anonymously, sorry!",
        "desc": "🎄 {title}\n\nAn anonymous chat for {max} friends. Pick a secret name and chat "
                "without the other members knowing who you are.\n\nTap the button below to join 👇",
        "short_desc": "🎄 Anonymous chat for {max} friends · secret names",
        "b_menu": "☰ Menu",
        "b_help": "❓ How it works",
        "b_name": "✏️ Change name",
        "b_lang": "🌐 Language",
        "b_ideas": "💡 Name ideas",
        "b_more": "🔄 More ideas",
        "b_back": "⬅️ Back",
        "b_cancel": "✖️ Cancel",
    },
    "ru": {
        "intro": "❄️ ✨ 🎄 ✨ ❄️\n\n<b>Добро пожаловать в {title}!</b>\n\n"
                 "{max} друзей. {max} тайных имён. Один уютный чат, где никто не знает, кто есть кто. 🤫\n\n"
                 "🎭 Выберите весёлое тайное имя — менять его можно когда угодно\n"
                 "💬 Общайтесь, шутите, отправляйте фото и голосовые\n"
                 "🤫 Другие участники не узнают, что это вы\n\n"
                 "Пора надевать маскировку! 👇",
        "ask_name": "✍️ <b>Придумайте себе тайное имя</b>\n\nПод этим именем вас будут видеть все в чате. "
                    "Напишите его ниже (от {min} до {max} символов) или нажмите 💡 за идеями.",
        "ideas": "💡 Нажмите на понравившееся имя — или напишите своё:",
        "name_len": "Имя должно быть от {min} до {max} символов. Попробуйте ещё раз.",
        "name_taken": "Это имя уже занято 😬 Попробуйте другое.",
        "done": "🎄 <b>Готово!</b> Теперь вы {plate}\n\n"
                "Всё, что вы мне отправите, получат остальные участники под вашим тайным именем. "
                "Чтобы ответить на сообщение, смахните его влево.",
        "full": "😔 Извините, все {max} мест заняты — чат заполнен.",
        "joined": "✨ В чате новый участник · {count}/{max}",
        "complete": "🎉 Все {max} мест заняты — чат в полном составе!",
        "menu": "🎄 <b>{title}</b>\n\nВы — {plate}\n👥 Участники: {count}/{max}",
        "help": "❓ <b>Как это работает</b>\n\n"
                "• Всё, что вы мне отправляете — текст, фото, голосовые, стикеры — получают все "
                "остальные участники под вашим тайным именем.\n"
                "• Никто из участников не знает, кто вы.\n"
                "• Смахните сообщение влево, чтобы ответить; ответ у всех появится в нужном месте.\n"
                "• Меняйте тайное имя когда угодно в ☰ Меню — никому об этом не сообщается.\n"
                "• Нажмите 🕶, чтобы отправить сообщение совсем без имени.",
        "anon_prompt": "🕶 <b>Анонимное сообщение</b>\n\nОтправьте следующее сообщение — текст, фото, "
                       "голосовое, что угодно. Оно будет доставлено <b>совсем без имени</b>.",
        "anon_sent": "🕶 Отправлено анонимно.",
        "anon_label": "Аноним",
        "b_anon": "🕶 Анонимно",
        "rename": "✏️ Напишите новое имя (от {min} до {max} символов) или нажмите 💡 за идеями.\n\n"
                  "🤫 Остальным не сообщат — а цвет у вас тоже сменится.",
        "lang_pick": "🌐 Выберите язык:",
        "alone": "🦗 Пока здесь только вы — поделитесь ссылкой на бота с друзьями!",
        "no_polls": "Опросы нельзя переслать анонимно, извините!",
        "desc": "🎄 {title}\n\nАнонимный чат для {max} друзей. Выберите тайное имя и общайтесь так, "
                "чтобы другие участники не знали, кто вы.\n\nНажмите кнопку ниже, чтобы присоединиться 👇",
        "short_desc": "🎄 Анонимный чат для {max} друзей · тайные имена",
        "b_menu": "☰ Меню",
        "b_help": "❓ Как это работает",
        "b_name": "✏️ Сменить имя",
        "b_lang": "🌐 Язык",
        "b_ideas": "💡 Идеи имён",
        "b_more": "🔄 Ещё идеи",
        "b_back": "⬅️ Назад",
        "b_cancel": "✖️ Отмена",
    },
    "hy": {
        "intro": "❄️ ✨ 🎄 ✨ ❄️\n\n<b>Բարի գալուստ {title}</b>\n\n"
                 "{max} ընկեր։ {max} գաղտնի անուն։ Մեկ հարմարավետ չաթ, որտեղ ոչ ոք չգիտի, "
                 "թե ով ով է։ 🤫\n\n"
                 "🎭 Ընտրեք զվարճալի գաղտնի անուն՝ կարող եք փոխել այն երբ ուզեք\n"
                 "💬 Զրուցեք, կատակեք, ուղարկեք լուսանկարներ և ձայնային հաղորդագրություններ\n"
                 "🤫 Մյուս մասնակիցները չեն իմանա, որ դա դուք եք\n\n"
                 "Ժամանակն է ծպտվելու 👇",
        "ask_name": "✍️ <b>Ընտրեք ձեր գաղտնի անունը</b>\n\nՉաթում բոլորը ձեզ կտեսնեն այս անունով։ "
                    "Գրեք այն ներքևում ({min}–{max} նիշ) կամ սեղմեք 💡՝ գաղափարների համար։",
        "ideas": "💡 Սեղմեք ձեզ դուր եկած անունը կամ գրեք ձերը․",
        "name_len": "Անունը պետք է լինի {min}–{max} նիշ։ Փորձեք կրկին։",
        "name_taken": "Այդ անունն արդեն զբաղված է 😬 Փորձեք մեկ ուրիշը։",
        "done": "🎄 <b>Պատրաստ է։</b> Դուք հիմա {plate} եք\n\n"
                "Այն ամենը, ինչ ուղարկեք ինձ, մյուս մասնակիցները կստանան ձեր գաղտնի անունով։ "
                "Հաղորդագրությանը պատասխանելու համար սահեցրեք այն ձախ։",
        "full": "😔 Ներողություն, բոլոր {max} տեղերը զբաղված են․ չաթը լիքն է։",
        "joined": "✨ Չաթին միացավ նոր մասնակից · {count}/{max}",
        "complete": "🎉 Բոլոր {max} տեղերը զբաղված են․ չաթը համալրված է։",
        "menu": "🎄 <b>{title}</b>\n\nԴուք՝ {plate}\n👥 Մասնակիցներ՝ {count}/{max}",
        "help": "❓ <b>Ինչպես է աշխատում</b>\n\n"
                "• Այն ամենը, ինչ ուղարկում եք ինձ՝ տեքստ, լուսանկար, ձայնային հաղորդագրություն, "
                "սթիքեր, մյուս բոլոր մասնակիցները ստանում են ձեր գաղտնի անունով։\n"
                "• Մասնակիցներից ոչ ոք չգիտի, թե ով եք դուք։\n"
                "• Պատասխանելու համար սահեցրեք հաղորդագրությունը ձախ․ բոլորը պատասխանը "
                "կտեսնեն ճիշտ տեղում։\n"
                "• Փոխեք ձեր գաղտնի անունը ցանկացած պահի ☰ Ընտրացանկից․ ոչ ոքի չի հայտնվի։\n"
                "• Սեղմեք 🕶՝ հաղորդագրությունն ընդհանրապես առանց անվան ուղարկելու համար։",
        "anon_prompt": "🕶 <b>Անանուն հաղորդագրություն</b>\n\nՈւղարկեք հաջորդ հաղորդագրությունը՝ "
                       "տեքստ, լուսանկար, ձայնային, ինչ ուզեք։ Այն կառաքվի <b>առանց որևէ անվան</b>։",
        "anon_sent": "🕶 Ուղարկվեց անանուն։",
        "anon_label": "Անանուն",
        "b_anon": "🕶 Անանուն",
        "rename": "✏️ Գրեք ձեր նոր անունը ({min}–{max} նիշ) կամ սեղմեք 💡՝ գաղափարների համար։\n\n"
                  "🤫 Մյուսներին չի հայտնվի, իսկ ձեր գույնը նույնպես կփոխվի։",
        "lang_pick": "🌐 Ընտրեք լեզուն․",
        "alone": "🦗 Առայժմ այստեղ միայն դուք եք․ կիսվեք բոտի հղումով ընկերների հետ։",
        "no_polls": "Ներողություն, հարցումները հնարավոր չէ անանուն փոխանցել։",
        "desc": "🎄 {title}\n\nԱնանուն չաթ {max} ընկերների համար։ Ընտրեք գաղտնի անուն ու զրուցեք՝ "
                "առանց մյուս մասնակիցների իմանալու, թե ով եք։\n\nՍեղմեք ներքևի կոճակը՝ միանալու համար 👇",
        "short_desc": "🎄 Անանուն չաթ {max} ընկերների համար · գաղտնի անուններ",
        "b_menu": "☰ Ընտրացանկ",
        "b_help": "❓ Ինչպես է աշխատում",
        "b_name": "✏️ Փոխել անունը",
        "b_lang": "🌐 Լեզու",
        "b_ideas": "💡 Անվան գաղափարներ",
        "b_more": "🔄 Այլ գաղափարներ",
        "b_back": "⬅️ Հետ",
        "b_cancel": "✖️ Չեղարկել",
    },
}

WELCOME = ("❄️ ✨ 🎄 ✨ ❄️\n\n"
           f"<b>{html.escape(CHAT_TITLE)}</b>\n"
           "<i>Welcome · Добро пожаловать · Բարի գալուստ</i>\n\n"
           "🌐 Choose your language\n"
           "🌐 Выберите язык\n"
           "🌐 Ընտրեք լեզուն")
FULL_ALL = "\n".join(T[l]["full"].format(max=MAX_MEMBERS) for l in ("hy", "ru", "en"))
MENU_LABELS = {T[l]["b_menu"] for l in T}
ANON_LABELS = {T[l]["b_anon"] for l in T}


def t(lang, key, **kw):
    text = T.get(lang or "en", T["en"])[key]
    return text.format(min=NAME_MIN, max=MAX_MEMBERS, **kw) if "{" in text else text


def name_rules(lang, key):
    return T.get(lang or "en", T["en"])[key].format(min=NAME_MIN, max=NAME_MAX)


# ───────────────────────────── database (member list only) ─────────────────────────────

os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS users (
    user_id  INTEGER PRIMARY KEY,
    lang     TEXT,
    stage    TEXT NOT NULL DEFAULT 'lang',   -- lang | name | done
    name     TEXT UNIQUE,
    dot      TEXT,                           -- colored dot before the name
    awaiting TEXT,                           -- 'rename' while typing a new name
    active   INTEGER NOT NULL DEFAULT 1,
    seat     INTEGER
);
""")

# upgrade a database made by an older version of this bot
_cols = {r["name"] for r in db.execute("PRAGMA table_info(users)")}
if "dot" not in _cols:
    db.execute("ALTER TABLE users ADD COLUMN dot TEXT")
if "seat" not in _cols:
    db.execute("ALTER TABLE users ADD COLUMN seat INTEGER")
    if "joined_at" in _cols:
        db.execute("UPDATE users SET seat=(SELECT COUNT(*) FROM users u2 WHERE u2.stage='done' "
                   "AND u2.joined_at<=users.joined_at) WHERE stage='done'")
for gone in ("joined_at", "emoji", "color", "pending_name", "renames"):   # no longer used
    if gone in _cols:
        try:
            db.execute(f"ALTER TABLE users DROP COLUMN {gone}")
        except sqlite3.OperationalError:
            db.execute(f"UPDATE users SET {gone}=NULL")
# people who were half-way through the old avatar/color steps go back to choosing a name
db.execute("UPDATE users SET stage='name' WHERE stage IN ('emoji', 'color')")
db.execute("UPDATE users SET awaiting=NULL WHERE awaiting='avatar'")

# wipe tables older versions may have stored (message links, real names, settings)
for old in ("posts", "copies", "members", "guesses", "settings"):
    db.execute(f"DROP TABLE IF EXISTS {old}")
db.commit()
db.execute("VACUUM")          # physically erase the deleted data from the file


def _give_missing_dots():
    for (uid,) in db.execute("SELECT user_id FROM users WHERE stage='done' AND dot IS NULL").fetchall():
        used = {r[0] for r in db.execute("SELECT dot FROM users WHERE dot IS NOT NULL")}
        free = [d for d in DOTS if d not in used] or DOTS
        db.execute("UPDATE users SET dot=? WHERE user_id=?", (random.choice(free), uid))
    db.commit()


def q(sql, *a):
    return db.execute(sql, a).fetchall()


def q1(sql, *a):
    return db.execute(sql, a).fetchone()


def run(sql, *a):
    cur = db.execute(sql, a)
    db.commit()
    return cur


def user(uid):
    return q1("SELECT * FROM users WHERE user_id=?", uid)


def members():
    """Everyone who finished setup, in seat order."""
    return q("SELECT * FROM users WHERE stage='done' ORDER BY seat")


def reachable():
    return [m for m in members() if m["active"]]


def seats_taken() -> int:
    return q1("SELECT COUNT(*) c FROM users WHERE stage='done'")["c"]


def name_taken(name, uid) -> bool:
    return bool(q1("SELECT 1 FROM users WHERE lower(name)=lower(?) AND user_id!=?", name, uid))


def pick_dot(uid, avoid=None):
    """A random color nobody else is using (and different from `avoid`)."""
    used = {r[0] for r in db.execute(
        "SELECT dot FROM users WHERE stage='done' AND dot IS NOT NULL AND user_id!=?", (uid,))}
    free = [d for d in DOTS if d not in used and d != avoid]
    return random.choice(free or [d for d in DOTS if d != avoid])


def names_in_use(uid):
    return {r[0].lower() for r in db.execute(
        "SELECT name FROM users WHERE name IS NOT NULL AND user_id!=?", (uid,))}


_give_missing_dots()


# ───────────────────────────── private identity log ─────────────────────────────

def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _who(tg_user):
    """(Telegram name, @username) of a Telegram account."""
    name = getattr(tg_user, "full_name", "") or ""
    handle = f"@{tg_user.username}" if getattr(tg_user, "username", None) else ""
    return name, handle


def _append_csv(path, header, row):
    try:
        new_file = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new_file:
                w.writerow(header)
            w.writerow(row)
    except OSError as e:
        log.warning("could not write %s: %s", os.path.basename(path), e)


def log_identity(tg_user, event, old_name, new_name):
    """Record a secret-name choice or change (operator only, never shown to members)."""
    when, (real, handle) = _utc_now(), _who(tg_user)
    _append_csv(IDENTITY_LOG,
                ["time_utc", "event", "telegram_id", "telegram_name",
                 "telegram_username", "old_secret_name", "new_secret_name"],
                [when, event, tg_user.id, real, handle, old_name or "", new_name])
    log.info("NAME | %s | %s | %s %s (id %s) | %s -> %s",
             when, event, real, handle, tg_user.id, old_name or "-", new_name)


def message_kind(message) -> str:
    for kind in ("text", "photo", "video", "animation", "voice", "audio", "video_note",
                 "sticker", "document", "location", "contact", "dice"):
        if getattr(message, kind, None):
            return kind
    return "other"


def log_anonymous(tg_user, secret_name, message):
    """Record an anonymous message with the real sender (operator only, never shown to members)."""
    when, (real, handle) = _utc_now(), _who(tg_user)
    kind = message_kind(message)
    text = message.text or message.caption or ""
    _append_csv(ANON_LOG,
                ["time_utc", "telegram_id", "telegram_name", "telegram_username",
                 "secret_name", "type", "text"],
                [when, tg_user.id, real, handle, secret_name or "", kind, text])
    log.info("ANON | %s | %s %s (id %s) as %s | %s: %s",
             when, real, handle, tg_user.id, secret_name or "-", kind, text)


# ───────────────────────────── reply threading (memory only) ─────────────────────────────
# Maps each relayed message to its copies so swipe-to-reply works for everyone.
# Holds only message numbers — no text — and is gone after a restart.

_post_ids = itertools.count(1)
POSTS: "OrderedDict[int, dict[int, int]]" = OrderedDict()     # post -> {chat_id: msg_id}
LOOKUP: dict[tuple[int, int], int] = {}                        # (chat_id, msg_id) -> post


def new_post() -> int:
    pid = next(_post_ids)
    POSTS[pid] = {}
    while len(POSTS) > REPLY_MEMORY:
        _, old = POSTS.popitem(last=False)
        for chat_id, msg_id in old.items():
            LOOKUP.pop((chat_id, msg_id), None)
    return pid


def remember(pid, chat_id, msg_id):
    if pid in POSTS:
        POSTS[pid].setdefault(chat_id, msg_id)
        LOOKUP[(chat_id, msg_id)] = pid


# ───────────────────────────── look and feel ─────────────────────────────

esc = html.escape


def plate(u) -> str:
    """How a secret name is shown: colored dot + bold name, e.g.  🟣 Disco Pickle"""
    name = f"<b>{esc(u['name'])}</b>"
    return f"{u['dot']} {name}" if u["dot"] else name


def anon_tag(lang) -> str:
    return f"🕶 <b>{t(lang, 'anon_label')}</b>"


def card(header: str, body_html: str) -> str:
    """A relayed message: the name tag on the first line, the message right under it."""
    body = (body_html or "").strip()
    return f"{header}\n{body}" if body else header


def menu_text(u):
    return t(u["lang"], "menu", title=esc(CHAT_TITLE), plate=plate(u), count=seats_taken())


def kb(rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row] for row in rows
    ])


def menu_kb(u):
    lang = u["lang"]
    return kb([
        [(t(lang, "b_anon"), "m:anon")],
        [(t(lang, "b_name"), "m:name"), (t(lang, "b_lang"), "m:lang")],
        [(t(lang, "b_help"), "m:help")],
    ])


def back_kb(lang, label="b_back"):
    return kb([[(t(lang, label), "m:back")]])


def name_prompt_kb(lang, cancel=False):
    rows = [[(t(lang, "b_ideas"), "ideas")]]
    if cancel:
        rows.append([(t(lang, "b_cancel"), "m:back")])
    return kb(rows)


def ideas_kb(uid, lang, cancel=False):
    pool = IDEAS.get(lang, IDEAS["en"])
    used = names_in_use(uid)
    free = [i for i, n in enumerate(pool) if n.lower() not in used]
    pick = random.sample(free, min(6, len(free)))
    rows = [[(pool[i], f"idea:{lang}:{i}")] for i in pick]
    rows.append([(t(lang, "b_more"), "ideas")])
    if cancel:
        rows.append([(t(lang, "b_cancel"), "m:back")])
    return kb(rows)


def lang_kb(with_back=None):
    rows = [[(label, f"lang:{code}")] for code, label in LANGS.items()]
    if with_back:
        rows.append([(t(with_back, "b_back"), "m:back")])
    return kb(rows)


def menu_button(lang):
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t(lang, "b_anon")),
                                          KeyboardButton(text=t(lang, "b_menu"))]],
                               resize_keyboard=True, is_persistent=True)


# ───────────────────────────── bot setup ─────────────────────────────

bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML,
                                              link_preview_is_disabled=True))
dp = Dispatcher()
private = F.chat.type == "private"


async def safe_send(chat_id, text, **kw):
    try:
        return await bot.send_message(chat_id, text, **kw)
    except TelegramForbiddenError:              # they blocked the bot; keep their seat
        run("UPDATE users SET active=0 WHERE user_id=?", chat_id)
    except TelegramBadRequest as e:
        log.warning("send failed: %s", e)
    return None


async def notify(key, exclude=None, **kw):
    """Send a system notice to every member, each in their own language."""
    for m in reachable():
        if m["user_id"] != exclude:
            await safe_send(m["user_id"], t(m["lang"], key, **kw))
            await asyncio.sleep(0.04)


async def safe_edit(cb: CallbackQuery, text, markup=None):
    try:
        await cb.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        pass


# ───────────────────────────── joining ─────────────────────────────

@dp.message(CommandStart(), private)
async def cmd_start(message: Message):
    uid = message.from_user.id
    u = user(uid)

    if u and u["stage"] == "done":
        run("UPDATE users SET active=1, awaiting=NULL WHERE user_id=?", uid)
        await message.answer(t(u["lang"], "b_menu"), reply_markup=menu_button(u["lang"]))
        await message.answer(menu_text(u), reply_markup=menu_kb(u))
        return

    if seats_taken() >= MAX_MEMBERS:
        await message.answer(t(u["lang"], "full") if u and u["lang"] else FULL_ALL,
                             reply_markup=ReplyKeyboardRemove())
        return

    if not u:
        run("INSERT INTO users(user_id) VALUES(?)", uid)
    else:
        run("UPDATE users SET stage='lang' WHERE user_id=?", uid)
    await message.answer(WELCOME, reply_markup=lang_kb())


@dp.callback_query(F.data.startswith("lang:"))
async def on_lang(cb: CallbackQuery):
    uid, lang = cb.from_user.id, cb.data.split(":", 1)[1]
    u = user(uid)
    if not u or lang not in LANGS:
        return await cb.answer()
    run("UPDATE users SET lang=? WHERE user_id=?", lang, uid)
    await cb.answer(LANGS[lang])

    if u["stage"] == "done":                   # changing language from the menu
        nu = user(uid)
        await safe_edit(cb, menu_text(nu), menu_kb(nu))
        await cb.message.answer("✅ " + LANGS[lang], reply_markup=menu_button(lang))
        return

    if seats_taken() >= MAX_MEMBERS:
        return await safe_edit(cb, t(lang, "full"))
    run("UPDATE users SET stage='name' WHERE user_id=?", uid)
    await safe_edit(cb, f"✅ {LANGS[lang]}")
    await cb.message.answer(t(lang, "intro", title=esc(CHAT_TITLE)))
    await cb.message.answer(name_rules(lang, "ask_name"), reply_markup=name_prompt_kb(lang))


def check_name(raw, u):
    """Returns (clean_name, None) or (None, error_text)."""
    lang = u["lang"]
    name = " ".join((raw or "").split())
    if not raw or name.startswith("/"):
        key = "ask_name" if u["stage"] == "name" else "rename"
        return None, name_rules(lang, key)
    if not NAME_MIN <= len(name) <= NAME_MAX:
        return None, name_rules(lang, "name_len")
    if name_taken(name, u["user_id"]):
        return None, t(lang, "name_taken")
    return name, None


async def save_name(message: Message, u, name, tg_user):
    """Save a valid name: finishes setup the first time; later renames are silent."""
    uid, lang = u["user_id"], u["lang"]

    if u["stage"] == "name":
        if seats_taken() >= MAX_MEMBERS:          # last check of the seat limit
            return await message.answer(t(lang, "full"), reply_markup=ReplyKeyboardRemove())
        log_identity(tg_user, "chose name", None, name)
        run("UPDATE users SET name=?, dot=?, stage='done', active=1, awaiting=NULL, "
            "seat=(SELECT COALESCE(MAX(seat), 0) + 1 FROM users) WHERE user_id=?",
            name, pick_dot(uid), uid)
        new = user(uid)
        count = seats_taken()
        await message.answer(t(lang, "done", plate=plate(new)), reply_markup=menu_button(lang))
        await message.answer(menu_text(new), reply_markup=menu_kb(new))
        await notify("joined", exclude=uid, count=count)
        if count >= MAX_MEMBERS:
            await notify("complete")
        return

    log_identity(tg_user, "renamed", u["name"], name)
    run("UPDATE users SET name=?, dot=?, awaiting=NULL WHERE user_id=?",
        name, pick_dot(uid, avoid=u["dot"]), uid)
    new = user(uid)
    await message.answer(menu_text(new), reply_markup=menu_kb(new))


def choosing_name(u) -> bool:
    return bool(u) and (u["stage"] == "name" or (u["stage"] == "done" and u["awaiting"] == "rename"))


@dp.callback_query(F.data == "ideas")
async def on_ideas(cb: CallbackQuery):
    u = user(cb.from_user.id)
    await cb.answer()
    if not choosing_name(u):
        return
    await safe_edit(cb, t(u["lang"], "ideas"),
                    ideas_kb(u["user_id"], u["lang"], cancel=u["stage"] == "done"))


@dp.callback_query(F.data.startswith("idea:"))
async def on_idea(cb: CallbackQuery):
    u = user(cb.from_user.id)
    if not choosing_name(u):
        return await cb.answer()
    try:
        _, lang, i = cb.data.split(":")
        idea = IDEAS[lang][int(i)]
    except (ValueError, KeyError, IndexError):
        return await cb.answer()
    name, error = check_name(idea, u)
    if error:
        await cb.answer(error, show_alert=True)
        return await safe_edit(cb, t(u["lang"], "ideas"),
                               ideas_kb(u["user_id"], u["lang"], cancel=u["stage"] == "done"))
    await cb.answer(name)
    await safe_edit(cb, f"✅ <b>{esc(name)}</b>")
    await save_name(cb.message, u, name, cb.from_user)


# ───────────────────────────── menu ─────────────────────────────

@dp.message(Command("menu", "help"), private)
async def cmd_menu(message: Message):
    u = user(message.from_user.id)
    if not u or u["stage"] != "done":
        return await cmd_start(message)
    run("UPDATE users SET awaiting=NULL WHERE user_id=?", u["user_id"])
    if message.text.startswith("/help"):
        return await message.answer(t(u["lang"], "help"), reply_markup=back_kb(u["lang"]))
    await message.answer(menu_text(u), reply_markup=menu_kb(u))


@dp.message(Command("anon"), private)
async def cmd_anon(message: Message):
    u = user(message.from_user.id)
    if not u or u["stage"] != "done":
        return await cmd_start(message)
    run("UPDATE users SET awaiting='anon' WHERE user_id=?", u["user_id"])
    await message.answer(t(u["lang"], "anon_prompt"), reply_markup=back_kb(u["lang"], "b_cancel"))


@dp.callback_query(F.data.startswith("m:"))
async def on_menu(cb: CallbackQuery):
    uid = cb.from_user.id
    u = user(uid)
    if not u or u["stage"] != "done":
        return await cb.answer()
    lang, action = u["lang"], cb.data[2:]
    await cb.answer()
    if action not in ("name", "anon"):
        run("UPDATE users SET awaiting=NULL WHERE user_id=?", uid)

    if action == "back":
        await safe_edit(cb, menu_text(u), menu_kb(u))
    elif action == "help":
        await safe_edit(cb, t(lang, "help"), back_kb(lang))
    elif action == "name":
        run("UPDATE users SET awaiting='rename' WHERE user_id=?", uid)
        await safe_edit(cb, name_rules(lang, "rename"), name_prompt_kb(lang, cancel=True))
    elif action == "lang":
        await safe_edit(cb, t(lang, "lang_pick"), lang_kb(with_back=lang))
    elif action == "anon":
        run("UPDATE users SET awaiting='anon' WHERE user_id=?", uid)
        await safe_edit(cb, t(lang, "anon_prompt"), back_kb(lang, "b_cancel"))


# ───────────────────────────── the relay ─────────────────────────────

CAPTION_TYPES = ("photo", "video", "animation", "document", "audio", "voice")


async def deliver(message: Message, to: int, header: str, rp):
    """Send one member their copy of a message. Returns the new message ids."""
    if message.text:
        try:
            sent = await bot.send_message(to, card(header, message.html_text), reply_parameters=rp)
            return [sent.message_id]
        except TelegramBadRequest:
            pass                                # too long / odd formatting → fallback below

    elif any(getattr(message, k) for k in CAPTION_TYPES):
        caption = card(header, message.html_text if message.caption else "")
        if len(caption) <= 1024:
            try:
                sent = await bot.copy_message(to, message.chat.id, message.message_id,
                                              caption=caption, reply_parameters=rp)
                return [sent.message_id]
            except TelegramBadRequest:
                pass

    # stickers, video notes, long texts…: name first, then the message as a reply to it
    tag = await bot.send_message(to, header, reply_parameters=rp)
    sent = await bot.copy_message(to, message.chat.id, message.message_id,
                                  reply_parameters=ReplyParameters(message_id=tag.message_id))
    return [tag.message_id, sent.message_id]


@dp.message(private)
async def on_message(message: Message):
    uid = message.from_user.id
    u = user(uid)
    if not u:
        if seats_taken() >= MAX_MEMBERS:
            return await message.answer(FULL_ALL)
        return await message.answer(WELCOME, reply_markup=lang_kb())
    lang = u["lang"]

    if u["stage"] == "lang":
        return await message.answer(WELCOME, reply_markup=lang_kb())

    # ── menu button ──
    if u["stage"] == "done" and message.text and message.text.strip() in MENU_LABELS:
        run("UPDATE users SET awaiting=NULL WHERE user_id=?", uid)
        return await message.answer(menu_text(u), reply_markup=menu_kb(u))

    # ── anonymous-message button ──
    if u["stage"] == "done" and message.text and message.text.strip() in ANON_LABELS:
        run("UPDATE users SET awaiting='anon' WHERE user_id=?", uid)
        return await message.answer(t(lang, "anon_prompt"), reply_markup=back_kb(lang, "b_cancel"))

    # ── typing a name (first time or renaming) ──
    if choosing_name(u):
        name, error = check_name(message.text, u)
        if error:
            return await message.answer(error, reply_markup=name_prompt_kb(lang, cancel=u["stage"] == "done"))
        return await save_name(message, u, name, message.from_user)

    # ── a normal message: pass it on ──
    if not u["active"]:
        run("UPDATE users SET active=1 WHERE user_id=?", uid)
    if message.text and message.text.startswith("/"):
        return await message.answer(menu_text(u), reply_markup=menu_kb(u))
    if message.poll:
        return await message.answer(t(lang, "no_polls"))

    anonymous = u["awaiting"] == "anon"          # one message only, then back to normal
    if anonymous:
        run("UPDATE users SET awaiting=NULL WHERE user_id=?", uid)
        log_anonymous(message.from_user, u["name"], message)

    pid = new_post()
    remember(pid, uid, message.message_id)
    reply_pid = LOOKUP.get((uid, message.reply_to_message.message_id)) if message.reply_to_message else None

    delivered = 0
    for r in reachable():
        if r["user_id"] == uid:
            continue
        rp = None
        target = POSTS.get(reply_pid, {}).get(r["user_id"]) if reply_pid else None
        if target:
            rp = ReplyParameters(message_id=target, allow_sending_without_reply=True)
        try:
            header = anon_tag(r["lang"]) if anonymous else plate(u)
            for mid in await deliver(message, r["user_id"], header, rp):
                remember(pid, r["user_id"], mid)
            delivered += 1
        except TelegramForbiddenError:
            run("UPDATE users SET active=0 WHERE user_id=?", r["user_id"])
        except TelegramBadRequest as e:
            log.warning("relay failed: %s", e)
        await asyncio.sleep(0.04)

    if delivered == 0:
        await message.answer(t(lang, "alone"))
    elif anonymous:
        await message.answer(t(lang, "anon_sent"))


# ───────────────────────────── main ─────────────────────────────

async def main():
    for code in (None, "ru", "hy"):
        lang = code or "en"
        await bot.set_my_commands([
            BotCommand(command="anon", description=t(lang, "b_anon").lstrip("🕶 ")),
            BotCommand(command="menu", description=t(lang, "b_menu").lstrip("☰ ")),
            BotCommand(command="help", description=t(lang, "b_help").lstrip("❓ ")),
        ], language_code=code)
        # the intro people see in an empty chat, before they tap Start
        try:
            await bot.set_my_description(t(lang, "desc", title=CHAT_TITLE)[:512], language_code=code)
            await bot.set_my_short_description(t(lang, "short_desc")[:120], language_code=code)
        except TelegramBadRequest as e:
            log.warning("could not set bot description: %s", e)
    log.info("Secret Elves bot is running (max %s members)", MAX_MEMBERS)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
