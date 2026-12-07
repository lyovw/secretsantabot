"""
Secret Elves — anonymous Telegram chat for a fixed group of 7.

Everyone talks to the bot in a private chat. On joining, each person picks a
language (Armenian / Russian / English), chooses a secret name (typed, or picked
from fun ideas), an emoji avatar and a color. Every message they send is passed
on to the other members under that name, so nobody knows who is who.

What is stored:
  • Message text, photos, etc. are never written to disk or to the logs.
  • The small table used to thread replies lives only in memory, holds message
    numbers (no content), and disappears whenever the bot restarts.
  • The member list (Telegram user id, secret name, emoji, color, language) is
    saved in the database so the bot can deliver messages.
  • identity_log.csv on the same volume records every secret-name choice and
    change: UTC time, Telegram id, Telegram name and @username, old and new
    secret name. Only the operator can read it; members never see it.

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
import unicodedata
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
NAME_MIN, NAME_MAX = 2, 24
IDENTITY_LOG = os.environ.get(
    "IDENTITY_LOG", os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "identity_log.csv"))
REPLY_MEMORY = 3000          # how many recent messages can be replied to (in memory only)

# The console logs never contain message content, names or user ids — only start-up info and errors.
logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("elves")
log.setLevel(logging.INFO)

EMOJIS = ["🦊", "🐼", "🐧", "🦄", "🐸", "🐙", "🦉", "🐨", "🐯", "🦁",
          "🐻", "🐰", "🐹", "🦔", "🐢", "🦖", "🐳", "🦩", "🐝", "🦋",
          "🎅", "🤶", "⛄", "🦌", "🧚", "👽", "🤖", "👻", "🍪", "🧁"]
COLORS = ["❤️", "🧡", "💛", "💚", "🩵", "💙", "💜", "🩷", "🤎", "🖤", "🤍"]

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
        "ask_name": "✍️ <b>Choose your secret name</b>\n\nThis is how everyone in the chat will see you. "
                    "Type it below ({min}–{max} characters) or tap 💡 for ideas.",
        "ideas": "💡 Tap a name you like — or just type your own:",
        "name_len": "The name must be {min}–{max} characters. Try again.",
        "name_taken": "Someone already has that name 😬 Try another one.",
        "ask_emoji": "Nice to meet you, <b>{name}</b>! 🎉\n\nNow pick your avatar — tap one below "
                     "or send me <b>any emoji</b>:",
        "emoji_taken": "That avatar was just taken — pick another one.",
        "ask_color": "🎨 <b>Last step</b> — pick your color:",
        "color_taken": "That color was just taken — pick another one.",
        "done": "🎄 <b>All set!</b> You are\n\n{plate}\n\n"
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
                "• Open ☰ Menu to change your name, avatar, color or language.",
        "intro": "❄️ ✨ 🎄 ✨ ❄️\n\n<b>Welcome to {title}!</b>\n\n"
                 "{max} friends. {max} secret names. One cozy chat where nobody knows who's who. 🤫\n\n"
                 "🎭 Pick a fun secret name, an avatar and a color\n"
                 "💬 Chat, joke, send photos and voice messages — completely anonymously\n"
                 "🤫 Other members won't know it's you\n\n"
                 "Time to put on your disguise! 👇",
        "desc": "🎄 {title}\n\nAn anonymous chat for {max} friends. Pick a secret name, an avatar and a "
                "color, then chat without the other members knowing who you are.\n\n"
                "Tap the button below to join 👇",
        "short_desc": "🎄 Anonymous chat for {max} friends · secret names · fun avatars",
        "rename": "✏️ Type your new name ({min}–{max} characters) or tap 💡 for ideas.\n\n"
                  "🤫 Others won't be told that you changed it.",
        "new_avatar": "🎭 Pick your new avatar — tap one below or send me <b>any emoji</b>:",
        "not_emoji": "That doesn't look like an emoji 🤔 Send a single emoji or tap one of the buttons.",
        "new_color": "🎨 Pick your new color:",
        "lang_pick": "🌐 Choose your language:",
        "finish_setup": "Please finish setting up first 👆",
        "alone": "🦗 You're the only one here so far — share the bot link with your friends!",
        "no_polls": "Polls can't be passed on anonymously, sorry!",
        "b_menu": "☰ Menu",
        "b_help": "❓ How it works",
        "b_name": "✏️ Change name",
        "b_avatar": "🎭 Change avatar",
        "b_color": "🎨 Change color",
        "b_lang": "🌐 Language",
        "b_ideas": "💡 Name ideas",
        "b_more": "🔄 More ideas",
        "b_back": "⬅️ Back",
        "b_cancel": "✖️ Cancel",
    },
    "ru": {
        "ask_name": "✍️ <b>Придумайте себе тайное имя</b>\n\nПод этим именем вас будут видеть все в чате. "
                    "Напишите его ниже (от {min} до {max} символов) или нажмите 💡 за идеями.",
        "ideas": "💡 Нажмите на понравившееся имя — или напишите своё:",
        "name_len": "Имя должно быть от {min} до {max} символов. Попробуйте ещё раз.",
        "name_taken": "Это имя уже занято 😬 Попробуйте другое.",
        "ask_emoji": "Приятно познакомиться, <b>{name}</b>! 🎉\n\nТеперь выберите аватар — нажмите "
                     "на вариант ниже или отправьте мне <b>любой эмодзи</b>:",
        "emoji_taken": "Этот аватар только что заняли — выберите другой.",
        "ask_color": "🎨 <b>Последний шаг</b> — выберите свой цвет:",
        "color_taken": "Этот цвет только что заняли — выберите другой.",
        "done": "🎄 <b>Готово!</b> Теперь вы\n\n{plate}\n\n"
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
                "• В ☰ Меню можно сменить имя, аватар, цвет и язык.",
        "intro": "❄️ ✨ 🎄 ✨ ❄️\n\n<b>Добро пожаловать в {title}!</b>\n\n"
                 "{max} друзей. {max} тайных имён. Один уютный чат, где никто не знает, кто есть кто. 🤫\n\n"
                 "🎭 Выберите весёлое тайное имя, аватар и цвет\n"
                 "💬 Общайтесь, шутите, отправляйте фото и голосовые — полностью анонимно\n"
                 "🤫 Другие участники не узнают, что это вы\n\n"
                 "Пора надевать маскировку! 👇",
        "desc": "🎄 {title}\n\nАнонимный чат для {max} друзей. Выберите тайное имя, аватар и цвет — "
                "и общайтесь так, чтобы другие участники не знали, кто вы.\n\n"
                "Нажмите кнопку ниже, чтобы присоединиться 👇",
        "short_desc": "🎄 Анонимный чат для {max} друзей · тайные имена · весёлые аватары",
        "rename": "✏️ Напишите новое имя (от {min} до {max} символов) или нажмите 💡 за идеями.\n\n"
                  "🤫 Остальным не сообщат, что вы сменили имя.",
        "new_avatar": "🎭 Выберите новый аватар — нажмите на вариант ниже или отправьте мне "
                      "<b>любой эмодзи</b>:",
        "not_emoji": "Это не похоже на эмодзи 🤔 Отправьте один эмодзи или нажмите на кнопку.",
        "new_color": "🎨 Выберите новый цвет:",
        "lang_pick": "🌐 Выберите язык:",
        "finish_setup": "Сначала завершите настройку 👆",
        "alone": "🦗 Пока здесь только вы — поделитесь ссылкой на бота с друзьями!",
        "no_polls": "Опросы нельзя переслать анонимно, извините!",
        "b_menu": "☰ Меню",
        "b_help": "❓ Как это работает",
        "b_name": "✏️ Сменить имя",
        "b_avatar": "🎭 Сменить аватар",
        "b_color": "🎨 Сменить цвет",
        "b_lang": "🌐 Язык",
        "b_ideas": "💡 Идеи имён",
        "b_more": "🔄 Ещё идеи",
        "b_back": "⬅️ Назад",
        "b_cancel": "✖️ Отмена",
    },
    "hy": {
        "ask_name": "✍️ <b>Ընտրեք ձեր գաղտնի անունը</b>\n\nՉաթում բոլորը ձեզ կտեսնեն այս անունով։ "
                    "Գրեք այն ներքևում ({min}–{max} նիշ) կամ սեղմեք 💡՝ գաղափարների համար։",
        "ideas": "💡 Սեղմեք ձեզ դուր եկած անունը կամ գրեք ձերը․",
        "name_len": "Անունը պետք է լինի {min}–{max} նիշ։ Փորձեք կրկին։",
        "name_taken": "Այդ անունն արդեն զբաղված է 😬 Փորձեք մեկ ուրիշը։",
        "ask_emoji": "Ուրախ եմ ծանոթանալ, <b>{name}</b> 🎉\n\nՀիմա ընտրեք ձեր ավատարը․ սեղմեք "
                     "ներքևի տարբերակներից մեկը կամ ուղարկեք ինձ <b>ցանկացած էմոջի</b>․",
        "emoji_taken": "Այդ ավատարն արդեն զբաղված է․ ընտրեք մեկ ուրիշը։",
        "ask_color": "🎨 <b>Վերջին քայլը</b>՝ ընտրեք ձեր գույնը․",
        "color_taken": "Այդ գույնն արդեն զբաղված է․ ընտրեք մեկ ուրիշը։",
        "done": "🎄 <b>Պատրաստ է։</b> Դուք հիմա\n\n{plate}\n\n"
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
                "• ☰ Ընտրացանկում կարող եք փոխել ձեր անունը, ավատարը, գույնը և լեզուն։",
        "intro": "❄️ ✨ 🎄 ✨ ❄️\n\n<b>Բարի գալուստ {title}</b>\n\n"
                 "{max} ընկեր։ {max} գաղտնի անուն։ Մեկ հարմարավետ չաթ, որտեղ ոչ ոք չգիտի, "
                 "թե ով ով է։ 🤫\n\n"
                 "🎭 Ընտրեք զվարճալի գաղտնի անուն, ավատար և գույն\n"
                 "💬 Զրուցեք, կատակեք, ուղարկեք լուսանկարներ և ձայնային հաղորդագրություններ՝ "
                 "լիովին անանուն\n"
                 "🤫 Մյուս մասնակիցները չեն իմանա, որ դա դուք եք\n\n"
                 "Ժամանակն է ծպտվելու 👇",
        "desc": "🎄 {title}\n\nԱնանուն չաթ {max} ընկերների համար։ Ընտրեք գաղտնի անուն, ավատար և "
                "գույն ու զրուցեք՝ առանց մյուս մասնակիցների իմանալու, թե ով եք։\n\n"
                "Սեղմեք ներքևի կոճակը՝ միանալու համար 👇",
        "short_desc": "🎄 Անանուն չաթ {max} ընկերների համար · գաղտնի անուններ · զվարճալի ավատարներ",
        "rename": "✏️ Գրեք ձեր նոր անունը ({min}–{max} նիշ) կամ սեղմեք 💡՝ գաղափարների համար։\n\n"
                  "🤫 Մյուսներին չի հայտնվի, որ դուք փոխել եք անունը։",
        "new_avatar": "🎭 Ընտրեք ձեր նոր ավատարը․ սեղմեք տարբերակներից մեկը կամ ուղարկեք ինձ "
                      "<b>ցանկացած էմոջի</b>․",
        "not_emoji": "Սա էմոջի չի թվում 🤔 Ուղարկեք մեկ էմոջի կամ սեղմեք կոճակներից մեկը։",
        "new_color": "🎨 Ընտրեք ձեր նոր գույնը․",
        "lang_pick": "🌐 Ընտրեք լեզուն․",
        "finish_setup": "Նախ ավարտեք կարգավորումը 👆",
        "alone": "🦗 Առայժմ այստեղ միայն դուք եք․ կիսվեք բոտի հղումով ընկերների հետ։",
        "no_polls": "Ներողություն, հարցումները հնարավոր չէ անանուն փոխանցել։",
        "b_menu": "☰ Ընտրացանկ",
        "b_help": "❓ Ինչպես է աշխատում",
        "b_name": "✏️ Փոխել անունը",
        "b_avatar": "🎭 Փոխել ավատարը",
        "b_color": "🎨 Փոխել գույնը",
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
    stage    TEXT NOT NULL DEFAULT 'lang',   -- lang | name | emoji | color | done
    name     TEXT UNIQUE,
    emoji    TEXT,
    color    TEXT,
    awaiting TEXT,                           -- 'rename' / 'avatar' while choosing a new one
    pending_name TEXT,                       -- name waiting for confirmation
    renames  INTEGER NOT NULL DEFAULT 0,     -- unused (kept for older databases)
    active   INTEGER NOT NULL DEFAULT 1,
    seat     INTEGER
);
""")

# upgrade a database made by an older version of this bot
_cols = {r["name"] for r in db.execute("PRAGMA table_info(users)")}
if "color" not in _cols:
    db.execute("ALTER TABLE users ADD COLUMN color TEXT")
if "pending_name" not in _cols:
    db.execute("ALTER TABLE users ADD COLUMN pending_name TEXT")
if "renames" not in _cols:
    db.execute("ALTER TABLE users ADD COLUMN renames INTEGER NOT NULL DEFAULT 0")
if "seat" not in _cols:
    db.execute("ALTER TABLE users ADD COLUMN seat INTEGER")
    if "joined_at" in _cols:
        db.execute("UPDATE users SET seat=(SELECT COUNT(*) FROM users u2 WHERE u2.stage='done' "
                   "AND u2.joined_at<=users.joined_at) WHERE stage='done'")
if "joined_at" in _cols:
    try:
        db.execute("ALTER TABLE users DROP COLUMN joined_at")
    except sqlite3.OperationalError:
        db.execute("UPDATE users SET joined_at=NULL")

# wipe every trace older versions may have stored (message links, real names, settings)
for old in ("posts", "copies", "members", "guesses", "settings"):
    db.execute(f"DROP TABLE IF EXISTS {old}")
db.commit()
db.execute("VACUUM")          # physically erase the deleted data from the file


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


def taken(column, uid):
    return {r[0] for r in db.execute(
        f"SELECT {column} FROM users WHERE {column} IS NOT NULL AND user_id!=?", (uid,))}


# ───────────────────────────── reply threading (memory only) ─────────────────────────────
# Maps each relayed message to its copies so swipe-to-reply works for everyone.
# Holds only message numbers — no text, no sender — and is gone after a restart.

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


def as_emoji(text):
    """Return the text if it is a single emoji (flags, skin tones, ZWJ families included), else None."""
    s = (text or "").strip()
    if not s or len(s) > 10:
        return None
    keycap = "\u20e3" in s
    has_symbol = False
    for ch in s:
        cat = unicodedata.category(ch)
        if cat == "So" or 0x1F1E6 <= ord(ch) <= 0x1F1FF:
            has_symbol = True
        elif cat in ("Sk", "Cf", "Mn", "Me"):
            continue
        elif keycap and ch in "0123456789#*":
            has_symbol = True
        else:
            return None
    return s if has_symbol else None


def plate(u) -> str:
    """Name tag, e.g.  💜 🦊 Disco Pickle 💜"""
    core = f"{u['emoji']} <b>{esc(u['name'])}</b>"
    return f"{u['color']} {core} {u['color']}" if u["color"] else core


def card(u, body_html: str) -> str:
    """How a relayed message looks: the name tag, then the message in a quote box."""
    head = plate(u)
    body = (body_html or "").strip()
    if not body:
        return head
    if "<blockquote" in body or "<pre" in body:      # Telegram can't nest these
        return f"{head}\n\n{body}"
    return f"{head}\n<blockquote>{body}</blockquote>"


def menu_text(u):
    return t(u["lang"], "menu", title=esc(CHAT_TITLE), plate=plate(u), count=seats_taken())


def kb(rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row] for row in rows
    ])


def menu_kb(u):
    lang = u["lang"]
    return kb([
        [(t(lang, "b_name"), "m:name"), (t(lang, "b_avatar"), "m:avatar")],
        [(t(lang, "b_color"), "m:color"), (t(lang, "b_lang"), "m:lang")],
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
    used = {n.lower() for n in taken("name", uid)}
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


def grid_kb(items, prefix, uid, column, lang=None, cancel=False, per_row=5):
    used = taken(column, uid)
    free = [(e, f"{prefix}:{i}") for i, e in enumerate(items) if e not in used]
    rows = [free[i:i + per_row] for i in range(0, len(free), per_row)]
    if cancel:
        rows.append([(t(lang, "b_cancel"), "m:back")])
    return kb(rows)


def emoji_kb(uid, lang=None, cancel=False):
    return grid_kb(EMOJIS, "emo", uid, "emoji", lang, cancel)


def color_kb(uid, lang=None, cancel=False):
    return grid_kb(COLORS, "col", uid, "color", lang, cancel, per_row=4)


def menu_button(lang):
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t(lang, "b_menu"))]],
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


async def notify_change(old, new):
    text = f"🎭 {plate(old)}  ➜  {plate(new)}"
    for m in reachable():
        if m["user_id"] != new["user_id"]:
            await safe_send(m["user_id"], text)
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


def log_identity(tg_user, event, old_name, new_name):
    """Append one line to the private identity log on the volume (never shown to members)."""
    try:
        new_file = not os.path.exists(IDENTITY_LOG)
        with open(IDENTITY_LOG, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new_file:
                w.writerow(["time_utc", "event", "telegram_id", "telegram_name",
                            "telegram_username", "old_secret_name", "new_secret_name"])
            w.writerow([
                datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                event,
                tg_user.id,
                getattr(tg_user, "full_name", "") or "",
                f"@{tg_user.username}" if getattr(tg_user, "username", None) else "",
                old_name or "",
                new_name,
            ])
    except OSError as e:
        log.warning("could not write identity log: %s", e)


async def save_name(message: Message, u, name, tg_user):
    """Save a valid name. Renames are unlimited and nobody else is told about them."""
    uid, lang = u["user_id"], u["lang"]
    log_identity(tg_user, "chose name" if u["stage"] == "name" else "renamed", u["name"], name)
    if u["stage"] == "name":
        run("UPDATE users SET name=?, pending_name=NULL, stage='emoji' WHERE user_id=?", name, uid)
        await message.answer(t(lang, "ask_emoji", name=esc(name)), reply_markup=emoji_kb(uid))
    else:
        run("UPDATE users SET name=?, pending_name=NULL, awaiting=NULL WHERE user_id=?", name, uid)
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


async def pick_from_grid(cb: CallbackQuery, items, column, kb_fn, taken_key):
    """Shared logic for the emoji and color pickers. Returns (user, value) or (None, None)."""
    uid = cb.from_user.id
    u = user(uid)
    try:
        value = items[int(cb.data.split(":", 1)[1])]
    except (ValueError, IndexError):
        await cb.answer()
        return None, None
    if not u:
        await cb.answer()
        return None, None
    if value in taken(column, uid):
        await cb.answer(t(u["lang"], taken_key), show_alert=True)
        try:
            await cb.message.edit_reply_markup(
                reply_markup=kb_fn(uid, u["lang"], cancel=u["stage"] == "done"))
        except TelegramBadRequest:
            pass
        return None, None
    await cb.answer(value)
    return u, value


@dp.callback_query(F.data.startswith("emo:"))
async def on_emoji(cb: CallbackQuery):
    u, emoji = await pick_from_grid(cb, EMOJIS, "emoji", emoji_kb, "emoji_taken")
    if not u or u["stage"] not in ("emoji", "done"):
        return
    uid, lang = u["user_id"], u["lang"]
    run("UPDATE users SET emoji=?, awaiting=NULL WHERE user_id=?", emoji, uid)
    if u["stage"] == "done":                   # changing avatar from the menu
        new = user(uid)
        await safe_edit(cb, menu_text(new), menu_kb(new))
        return await notify_change(u, new)
    run("UPDATE users SET stage='color' WHERE user_id=?", uid)
    await safe_edit(cb, f"✅ {emoji}")
    await cb.message.answer(t(lang, "ask_color"), reply_markup=color_kb(uid))


@dp.callback_query(F.data.startswith("col:"))
async def on_color(cb: CallbackQuery):
    u, color = await pick_from_grid(cb, COLORS, "color", color_kb, "color_taken")
    if not u or u["stage"] not in ("color", "done"):
        return
    uid, lang = u["user_id"], u["lang"]

    if u["stage"] == "done":                   # changing color from the menu
        run("UPDATE users SET color=? WHERE user_id=?", color, uid)
        new = user(uid)
        await safe_edit(cb, menu_text(new), menu_kb(new))
        return await notify_change(u, new)

    # finishing setup — check the seat limit one last time
    if seats_taken() >= MAX_MEMBERS:
        return await safe_edit(cb, t(lang, "full"))
    run("UPDATE users SET color=?, stage='done', active=1, "
        "seat=(SELECT COALESCE(MAX(seat), 0) + 1 FROM users) WHERE user_id=?", color, uid)
    u = user(uid)
    count = seats_taken()
    await safe_edit(cb, f"✅ {color}")
    await cb.message.answer(t(lang, "done", plate=plate(u)), reply_markup=menu_button(lang))
    await cb.message.answer(menu_text(u), reply_markup=menu_kb(u))
    await notify("joined", exclude=uid, count=count)
    if count >= MAX_MEMBERS:
        await notify("complete")


async def typed_emoji(message: Message, u):
    """Someone sent an emoji as text to use as their avatar."""
    uid, lang = u["user_id"], u["lang"]
    in_menu = u["stage"] == "done"
    emoji = as_emoji(message.text)
    if not emoji:
        return await message.answer(t(lang, "not_emoji"),
                                    reply_markup=emoji_kb(uid, lang, cancel=in_menu))
    if emoji in taken("emoji", uid):
        return await message.answer(t(lang, "emoji_taken"),
                                    reply_markup=emoji_kb(uid, lang, cancel=in_menu))
    if in_menu:
        run("UPDATE users SET emoji=?, awaiting=NULL WHERE user_id=?", emoji, uid)
        new = user(uid)
        await message.answer(menu_text(new), reply_markup=menu_kb(new))
        return await notify_change(u, new)
    run("UPDATE users SET emoji=?, stage='color' WHERE user_id=?", emoji, uid)
    await message.answer(f"✅ {emoji}")
    await message.answer(t(lang, "ask_color"), reply_markup=color_kb(uid))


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


@dp.callback_query(F.data.startswith("m:"))
async def on_menu(cb: CallbackQuery):
    uid = cb.from_user.id
    u = user(uid)
    if not u or u["stage"] != "done":
        return await cb.answer()
    lang, action = u["lang"], cb.data[2:]
    await cb.answer()
    if action not in ("name", "avatar"):
        run("UPDATE users SET awaiting=NULL, pending_name=NULL WHERE user_id=?", uid)

    if action == "back":
        await safe_edit(cb, menu_text(u), menu_kb(u))
    elif action == "help":
        await safe_edit(cb, t(lang, "help"), back_kb(lang))
    elif action == "name":
        run("UPDATE users SET awaiting='rename', pending_name=NULL WHERE user_id=?", uid)
        await safe_edit(cb, name_rules(lang, "rename"), name_prompt_kb(lang, cancel=True))
    elif action == "avatar":
        run("UPDATE users SET awaiting='avatar', pending_name=NULL WHERE user_id=?", uid)
        await safe_edit(cb, t(lang, "new_avatar"), emoji_kb(uid, lang, cancel=True))
    elif action == "color":
        await safe_edit(cb, t(lang, "new_color"), color_kb(uid, lang, cancel=True))
    elif action == "lang":
        await safe_edit(cb, t(lang, "lang_pick"), lang_kb(with_back=lang))


# ───────────────────────────── the relay ─────────────────────────────

CAPTION_TYPES = ("photo", "video", "animation", "document", "audio", "voice")


async def deliver(message: Message, to: int, sender, rp):
    """Send one member their copy of a message. Returns the new message ids."""
    if message.text:
        try:
            sent = await bot.send_message(to, card(sender, message.html_text), reply_parameters=rp)
            return [sent.message_id]
        except TelegramBadRequest:
            pass                                # too long / odd formatting → fallback below

    elif any(getattr(message, k) for k in CAPTION_TYPES):
        caption = card(sender, message.html_text if message.caption else "")
        if len(caption) <= 1024:
            try:
                sent = await bot.copy_message(to, message.chat.id, message.message_id,
                                              caption=caption, reply_parameters=rp)
                return [sent.message_id]
            except TelegramBadRequest:
                pass

    # stickers, video notes, long texts…: name tag first, then the message as a reply to it
    tag = await bot.send_message(to, plate(sender), reply_parameters=rp)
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

    # ── setup steps ──
    if u["stage"] == "lang":
        return await message.answer(WELCOME, reply_markup=lang_kb())
    if u["stage"] == "emoji" or (u["stage"] == "done" and u["awaiting"] == "avatar"
                                 and not (message.text and message.text.strip() in MENU_LABELS)):
        return await typed_emoji(message, u)
    if u["stage"] == "color":
        return await message.answer(t(lang, "finish_setup"), reply_markup=color_kb(uid))

    # ── menu button ──
    if u["stage"] == "done" and message.text and message.text.strip() in MENU_LABELS:
        run("UPDATE users SET awaiting=NULL WHERE user_id=?", uid)
        return await message.answer(menu_text(u), reply_markup=menu_kb(u))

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
            for mid in await deliver(message, r["user_id"], u, rp):
                remember(pid, r["user_id"], mid)
            delivered += 1
        except TelegramForbiddenError:
            run("UPDATE users SET active=0 WHERE user_id=?", r["user_id"])
        except TelegramBadRequest as e:
            log.warning("relay failed: %s", e)
        await asyncio.sleep(0.04)

    if delivered == 0:
        await message.answer(t(lang, "alone"))


# ───────────────────────────── main ─────────────────────────────

async def main():
    for code in (None, "ru", "hy"):
        lang = code or "en"
        await bot.set_my_commands([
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
