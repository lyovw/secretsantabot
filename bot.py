"""
Secret Elves — an anonymous Telegram chat bot for a small group (10–20 people).

Everyone talks to the bot in a private chat. The bot relays each message to all
other members under a funny pseudonym + emoji avatar, so nobody knows who is who.

Game: "Guess Who" — the admin opens a guessing round, every member guesses the
real name behind each pseudonym, then the admin runs a dramatic reveal. Whoever
guessed the most correctly is crowned  👑 Secret Santa of the Year.

Run:  BOT_TOKEN=123:abc python bot.py
"""

import asyncio
import html
import logging
import os
import random
import sqlite3
import time

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReplyParameters,
)

# ───────────────────────────── config ─────────────────────────────

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_IDS = {int(x) for x in os.environ.get("ADMIN_IDS", "").replace(" ", "").split(",") if x}
DB_PATH = os.environ.get("DB_PATH", "elves.db")
CHAT_TITLE = os.environ.get("CHAT_TITLE", "Secret Elves")
YEAR = time.strftime("%Y")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("elves")

# ───────────────────────────── funny names ─────────────────────────────

TITLES = ["Sir", "Lady", "Captain", "Duchess", "Professor", "Count", "Baron", "Auntie",
          "Uncle", "Grand Wizard", "Agent", "Chef", "Doctor", "Lord", "Madame", "Admiral"]
ADJECTIVES = ["Wobbly", "Sparkly", "Grumpy", "Sneaky", "Jolly", "Soggy", "Fluffy", "Turbo",
              "Crispy", "Sleepy", "Spicy", "Frosty", "Tinsel-Toed", "Jingle-Footed", "Cinnamon",
              "Marshmallow", "Glittery", "Cranky", "Squishy", "Mysterious", "Toasty", "Wiggly"]
NOUNS = ["Gingerbread", "Pickle", "Walrus", "Snowman", "Reindeer", "Penguin", "Pudding",
         "Noodle", "Mitten", "Sprout", "Yeti", "Cupcake", "Pinecone", "Llama", "Snowflake",
         "Nutcracker", "Meatball", "Teapot", "Bauble", "Sock", "Muffin", "Eggnog"]
AVATARS = ["🐧", "🦄", "🎅", "🤶", "🦌", "⛄", "🦊", "🐸", "🐙", "🦉", "🐹", "🐼", "🦔",
           "🐢", "🦖", "👽", "🤖", "🧚", "🍪", "🥨", "🦩", "🐳", "🐨", "🦦", "🐲", "🐝",
           "🦥", "🐿️", "🧁", "🍩", "🦝", "🐻‍❄️"]


def silly_name() -> str:
    t, a, n = random.choice(TITLES), random.choice(ADJECTIVES), random.choice(NOUNS)
    return random.choice([
        f"{t} {a} {n}",
        f"{a} {n}",
        f"{t} {n}",
        f"{n} the {a}",
    ])


# ───────────────────────────── database ─────────────────────────────

os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS members (
    user_id       INTEGER PRIMARY KEY,
    pseudonym     TEXT UNIQUE NOT NULL,
    avatar        TEXT NOT NULL,
    real_name     TEXT NOT NULL,
    awaiting_real INTEGER NOT NULL DEFAULT 1,
    crowned       INTEGER NOT NULL DEFAULT 0,
    active        INTEGER NOT NULL DEFAULT 1,
    joined_at     INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS posts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id  INTEGER NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS copies (
    post_id INTEGER NOT NULL,
    chat_id INTEGER NOT NULL,
    msg_id  INTEGER NOT NULL,
    PRIMARY KEY (chat_id, msg_id)
);
CREATE INDEX IF NOT EXISTS copies_by_post ON copies(post_id, chat_id);
CREATE TABLE IF NOT EXISTS guesses (
    guesser_id INTEGER NOT NULL,
    target_id  INTEGER NOT NULL,
    guessed_id INTEGER NOT NULL,
    PRIMARY KEY (guesser_id, target_id)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
""")
db.commit()


def q(sql, *args):
    return db.execute(sql, args).fetchall()


def q1(sql, *args):
    return db.execute(sql, args).fetchone()


def run(sql, *args):
    cur = db.execute(sql, args)
    db.commit()
    return cur


def get_setting(key, default=None):
    row = q1("SELECT value FROM settings WHERE key=?", key)
    return row["value"] if row else default


def set_setting(key, value):
    run("INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, str(value))


def member(uid):
    return q1("SELECT * FROM members WHERE user_id=?", uid)


def active_members():
    return q("SELECT * FROM members WHERE active=1 ORDER BY joined_at")


def game_state() -> str:          # off | open | revealed
    return get_setting("game", "off")


def is_admin(uid) -> bool:
    if ADMIN_IDS:
        return uid in ADMIN_IDS
    return str(uid) == get_setting("admin_id")   # fallback: first person to /start


def unique_pseudonym() -> str:
    for _ in range(500):
        name = silly_name()
        if not q1("SELECT 1 FROM members WHERE lower(pseudonym)=lower(?)", name):
            return name
    return f"{silly_name()} #{random.randint(10, 99)}"


def unique_avatar(exclude=None) -> str:
    used = {r["avatar"] for r in q("SELECT avatar FROM members WHERE active=1")}
    free = [a for a in AVATARS if a not in used and a != exclude]
    return random.choice(free or [a for a in AVATARS if a != exclude])


# ───────────────────────────── formatting ─────────────────────────────

esc = html.escape


def plate(m) -> str:
    """The name tag shown above every relayed message."""
    crown = "👑 " if m["crowned"] else ""
    return f"{m['avatar']} <b>{crown}{esc(m['pseudonym'])}</b>"


def plate_plain(m) -> str:
    return f"{m['avatar']} {m['pseudonym']}"


HELP = (
    f"🎄 <b>{CHAT_TITLE}</b> — anonymous elf chat\n\n"
    "Anything you send me is passed on to everyone else under your secret name. "
    "Swipe to reply to a message and the reply threads for everyone.\n\n"
    "<b>Your disguise</b>\n"
    "/reroll — get a new random name\n"
    "/name <i>Your Silly Name</i> — pick your own name\n"
    "/avatar — get a new emoji avatar\n"
    "/realname <i>Anna</i> — the real name used in the Guess Who game\n"
    "/me — see your current disguise\n\n"
    "<b>Everyone</b>\n"
    "/who — list of all elves in disguise\n"
    "/guess — continue your Guess Who cards\n"
    "/leave — leave the chat\n"
)

ADMIN_HELP = (
    "\n<b>Admin</b>\n"
    "/guessgame — open the Guess Who round\n"
    "/progress — how many guesses each elf has made\n"
    "/reveal — unmask everyone and crown the Secret Santa of the Year\n"
    "/resetgame — wipe guesses and start over\n"
)

# ───────────────────────────── bot setup ─────────────────────────────

bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML,
                                              link_preview_is_disabled=True))
dp = Dispatcher()
private = F.chat.type == "private"


async def safe_send(chat_id, text, **kw):
    try:
        return await bot.send_message(chat_id, text, **kw)
    except TelegramForbiddenError:          # user blocked the bot
        run("UPDATE members SET active=0 WHERE user_id=?", chat_id)
    except TelegramBadRequest as e:
        log.warning("send to %s failed: %s", chat_id, e)
    return None


async def broadcast(text, exclude=None, **kw):
    for m in active_members():
        if m["user_id"] != exclude:
            await safe_send(m["user_id"], text, **kw)
            await asyncio.sleep(0.04)       # stay well under Telegram's rate limit


# ───────────────────────────── joining & identity ─────────────────────────────

@dp.message(CommandStart(), private)
async def cmd_start(message: Message):
    uid = message.from_user.id
    m = member(uid)
    if not ADMIN_IDS and get_setting("admin_id") is None:
        set_setting("admin_id", uid)

    if m and m["active"]:
        await message.answer(f"You're already in disguise as {plate(m)} 🕵️\n\n" + HELP)
        return

    if m:   # coming back after /leave
        run("UPDATE members SET active=1, avatar=? WHERE user_id=?", unique_avatar(), uid)
    else:
        run("INSERT INTO members(user_id, pseudonym, avatar, real_name, joined_at) "
            "VALUES(?,?,?,?,?)",
            uid, unique_pseudonym(), unique_avatar(),
            (message.from_user.first_name or "Mystery Elf")[:40], int(time.time()))
    m = member(uid)

    count = len(active_members())
    await message.answer(
        f"🎅 Welcome to <b>{esc(CHAT_TITLE)}</b>!\n\n"
        f"From now on you are\n\n{plate(m)}\n\n"
        f"There are {count} elves here. Nobody can see who you are — everything you send "
        "me goes to the others under your secret name.\n\n"
        "Don't like the name? /reroll or /name <i>Something Silly</i>.\n\n"
        "<b>One last thing:</b> type your <b>real first name</b> as your friends know it. "
        "It stays secret until the big reveal at the end of the Guess Who game."
    )
    if m["awaiting_real"] == 0:
        run("UPDATE members SET awaiting_real=1 WHERE user_id=?", uid)
    await broadcast(f"✨ {plate(m)} has sneaked into the workshop!", exclude=uid)


@dp.message(Command("help"), private)
async def cmd_help(message: Message):
    text = HELP + (ADMIN_HELP if is_admin(message.from_user.id) else "")
    await message.answer(text)


@dp.message(Command("me"), private)
async def cmd_me(message: Message):
    m = member(message.from_user.id)
    if not m:
        return await message.answer("Tap /start to join first.")
    await message.answer(f"You are {plate(m)}\nReal name (secret): <tg-spoiler>{esc(m['real_name'])}</tg-spoiler>")


def renames_locked() -> bool:
    return game_state() == "open"


async def announce_rename(old, new):
    await broadcast(f"🎭 {plate(old)} is now known as {plate(new)}", exclude=new["user_id"])


@dp.message(Command("reroll"), private)
async def cmd_reroll(message: Message):
    m = member(message.from_user.id)
    if not m:
        return await message.answer("Tap /start to join first.")
    if renames_locked():
        return await message.answer("🔒 Names are frozen while the Guess Who game is running.")
    run("UPDATE members SET pseudonym=? WHERE user_id=?", unique_pseudonym(), m["user_id"])
    new = member(m["user_id"])
    await message.answer(f"Poof! You are now {plate(new)}\n/reroll again if you like.")
    await announce_rename(m, new)


@dp.message(Command("name"), private)
async def cmd_name(message: Message, command: CommandObject):
    m = member(message.from_user.id)
    if not m:
        return await message.answer("Tap /start to join first.")
    if renames_locked():
        return await message.answer("🔒 Names are frozen while the Guess Who game is running.")
    name = " ".join((command.args or "").split())[:32]
    if len(name) < 2:
        return await message.answer("Usage: /name Baroness Von Sprinkles")
    if q1("SELECT 1 FROM members WHERE lower(pseudonym)=lower(?) AND user_id!=?", name, m["user_id"]):
        return await message.answer("Another elf already has that name 😬 Try another.")
    run("UPDATE members SET pseudonym=? WHERE user_id=?", name, m["user_id"])
    new = member(m["user_id"])
    await message.answer(f"Done! You are now {plate(new)}")
    await announce_rename(m, new)


@dp.message(Command("avatar"), private)
async def cmd_avatar(message: Message):
    m = member(message.from_user.id)
    if not m:
        return await message.answer("Tap /start to join first.")
    if renames_locked():
        return await message.answer("🔒 Avatars are frozen while the Guess Who game is running.")
    run("UPDATE members SET avatar=? WHERE user_id=?", unique_avatar(exclude=m["avatar"]), m["user_id"])
    new = member(m["user_id"])
    await message.answer(f"New look: {plate(new)}")
    await announce_rename(m, new)


def real_name_taken(name, uid) -> bool:
    return bool(q1("SELECT 1 FROM members WHERE lower(real_name)=lower(?) AND user_id!=? AND active=1",
                   name, uid))


@dp.message(Command("realname"), private)
async def cmd_realname(message: Message, command: CommandObject):
    m = member(message.from_user.id)
    if not m:
        return await message.answer("Tap /start to join first.")
    if renames_locked():
        return await message.answer("🔒 Real names are frozen while the Guess Who game is running.")
    name = " ".join((command.args or "").split())[:40]
    if len(name) < 2:
        return await message.answer("Usage: /realname Anna")
    if real_name_taken(name, m["user_id"]):
        return await message.answer("Someone already uses that name — add a last initial, e.g. <i>Anna K</i>.")
    run("UPDATE members SET real_name=?, awaiting_real=0 WHERE user_id=?", name, m["user_id"])
    await message.answer(f"Got it — your secret real name is <tg-spoiler>{esc(name)}</tg-spoiler> 🤫")


@dp.message(Command("who"), private)
async def cmd_who(message: Message):
    ms = active_members()
    lines = [f"🎄 <b>{len(ms)} elves in disguise</b>\n"] + [plate(m) for m in ms]
    await message.answer("\n".join(lines))


@dp.message(Command("leave"), private)
async def cmd_leave(message: Message):
    m = member(message.from_user.id)
    if not m or not m["active"]:
        return
    run("UPDATE members SET active=0 WHERE user_id=?", m["user_id"])
    await message.answer("You've left the workshop. Tap /start to come back any time.")
    await broadcast(f"👋 {plate(m)} slipped out through the chimney.")


@dp.message(Command("myid"), private)
async def cmd_myid(message: Message):
    await message.answer(f"Your Telegram ID: <code>{message.from_user.id}</code>")


# ───────────────────────────── Guess Who game ─────────────────────────────

def targets_for(guesser_id):
    """Everyone except the guesser, in a stable order."""
    return [m for m in active_members() if m["user_id"] != guesser_id]


def guess_keyboard(guesser_id, target_id, chosen=None):
    options = sorted(targets_for(guesser_id), key=lambda m: m["real_name"].lower())
    buttons = [
        InlineKeyboardButton(
            text=("✅ " if o["user_id"] == chosen else "") + o["real_name"],
            callback_data=f"g:{target_id}:{o['user_id']}",
        )
        for o in options
    ]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def next_unanswered(guesser_id):
    done = {r["target_id"] for r in q("SELECT target_id FROM guesses WHERE guesser_id=?", guesser_id)}
    for t in targets_for(guesser_id):
        if t["user_id"] not in done:
            return t
    return None


async def send_card(guesser_id) -> bool:
    t = next_unanswered(guesser_id)
    if not t:
        return False
    total = len(targets_for(guesser_id))
    done = total - sum(1 for x in targets_for(guesser_id)
                       if not q1("SELECT 1 FROM guesses WHERE guesser_id=? AND target_id=?",
                                 guesser_id, x["user_id"]))
    await safe_send(
        guesser_id,
        f"🕵️ <b>Card {done + 1} of {total}</b>\n\nWho is really hiding behind\n\n{plate(t)} ?",
        reply_markup=guess_keyboard(guesser_id, t["user_id"]),
    )
    return True


@dp.message(Command("guessgame"), private)
async def cmd_guessgame(message: Message):
    if not is_admin(message.from_user.id):
        return
    if game_state() == "open":
        return await message.answer("The game is already running. /progress or /reveal.")
    ms = active_members()
    if len(ms) < 3:
        return await message.answer("Need at least 3 elves to play.")
    missing = [m for m in ms if m["awaiting_real"]]
    if missing:
        names = "\n".join(plate(m) for m in missing)
        await message.answer(f"⚠️ These elves haven't typed their real name yet "
                             f"(their Telegram first name will be used):\n{names}")
        run("UPDATE members SET awaiting_real=0 WHERE active=1")
    run("DELETE FROM guesses")
    set_setting("game", "open")
    await broadcast(
        "🎁🎁🎁 <b>GUESS WHO — the game is ON!</b> 🎁🎁🎁\n\n"
        f"For each of the {len(ms) - 1} other elves, guess the real person behind the disguise. "
        "You can change an answer by tapping another name, right up until the reveal.\n\n"
        f"Whoever gets the most right becomes\n👑 <b>Secret Santa of the Year {YEAR}</b> 👑\n\n"
        "Names and avatars are frozen until the reveal. Good luck, detective! 🔍"
    )
    for m in ms:
        await send_card(m["user_id"])
        await asyncio.sleep(0.05)


@dp.message(Command("guess"), private)
async def cmd_guess(message: Message):
    uid = message.from_user.id
    if game_state() != "open":
        return await message.answer("No Guess Who game is running right now.")
    if not await send_card(uid):
        await message.answer("✅ You've guessed everyone! Tap any old card to change an answer. "
                             "Now wait for the grand reveal… 🥁")


@dp.callback_query(F.data.startswith("g:"))
async def on_guess(cb: CallbackQuery):
    uid = cb.from_user.id
    if game_state() != "open":
        return await cb.answer("The guessing is closed!", show_alert=True)
    try:
        _, target_id, guessed_id = cb.data.split(":")
        target_id, guessed_id = int(target_id), int(guessed_id)
    except ValueError:
        return await cb.answer()
    if not member(uid) or target_id == uid:
        return await cb.answer()

    first_time = not q1("SELECT 1 FROM guesses WHERE guesser_id=? AND target_id=?", uid, target_id)
    run("INSERT INTO guesses(guesser_id, target_id, guessed_id) VALUES(?,?,?) "
        "ON CONFLICT(guesser_id, target_id) DO UPDATE SET guessed_id=excluded.guessed_id",
        uid, target_id, guessed_id)
    g = member(guessed_id)
    await cb.answer(f"Locked in: {g['real_name'] if g else '?'}")
    try:
        await cb.message.edit_reply_markup(reply_markup=guess_keyboard(uid, target_id, guessed_id))
    except TelegramBadRequest:
        pass

    if first_time and not await send_card(uid):
        await safe_send(uid, "🎉 <b>All cards done!</b> You can still tap any card above to change "
                             "your mind. Now we wait for the grand reveal… 🥁")
        for a in active_members():
            if is_admin(a["user_id"]):
                me = member(uid)
                await safe_send(a["user_id"], f"📝 {plate(me)} finished guessing.")


@dp.message(Command("progress"), private)
async def cmd_progress(message: Message):
    if not is_admin(message.from_user.id):
        return
    ms = active_members()
    lines = [f"📊 <b>Guess Who progress</b> ({game_state()})\n"]
    for m in ms:
        n = q1("SELECT COUNT(*) c FROM guesses WHERE guesser_id=?", m["user_id"])["c"]
        total = len(ms) - 1
        lines.append(f"{'✅' if n >= total else '⏳'} {plate(m)} — {n}/{total}")
    await message.answer("\n".join(lines))


@dp.message(Command("resetgame"), private)
async def cmd_resetgame(message: Message):
    if not is_admin(message.from_user.id):
        return
    run("DELETE FROM guesses")
    run("UPDATE members SET crowned=0")
    set_setting("game", "off")
    await message.answer("Game reset. Names can change again. /guessgame to start a new round.")


@dp.message(Command("reveal"), private)
async def cmd_reveal(message: Message):
    if not is_admin(message.from_user.id):
        return
    if game_state() != "open":
        return await message.answer("Start a round with /guessgame first.")
    set_setting("game", "revealed")
    ms = active_members()
    by_id = {m["user_id"]: m for m in ms}

    # scores
    scores = []
    for m in ms:
        rows = q("SELECT target_id, guessed_id FROM guesses WHERE guesser_id=?", m["user_id"])
        right = sum(1 for r in rows if r["target_id"] == r["guessed_id"] and r["target_id"] in by_id)
        scores.append((right, len(rows), m))
    scores.sort(key=lambda s: (-s[0], s[2]["real_name"].lower()))
    total = len(ms) - 1

    await broadcast("🥁🥁🥁\n\n🎭 <b>THE GRAND UNMASKING</b> 🎭\n\nGuessing is closed. "
                    "Masks off in 3… 2… 1…")
    await asyncio.sleep(3)

    order = ms[:]
    random.shuffle(order)
    for m in order:
        # how many people guessed this elf correctly
        fooled = q1("SELECT COUNT(*) c FROM guesses WHERE target_id=? AND guessed_id!=target_id",
                    m["user_id"])["c"]
        caught = q1("SELECT COUNT(*) c FROM guesses WHERE target_id=? AND guessed_id=target_id",
                    m["user_id"])["c"]
        await broadcast(f"{plate(m)}\n   ➜ is… <b>{esc(m['real_name'])}</b>!\n"
                        f"   <i>spotted by {caught}, fooled {fooled}</i>")
        await asyncio.sleep(2)

    # best disguise = fooled the most people
    disguise = max(ms, key=lambda m: q1(
        "SELECT COUNT(*) c FROM guesses WHERE target_id=? AND guessed_id!=target_id", m["user_id"])["c"])

    medals = ["🥇", "🥈", "🥉"]
    board = ["🏆 <b>LEADERBOARD</b>\n"]
    rank, prev = 0, None
    for i, (right, answered, m) in enumerate(scores):
        if right != prev:
            rank, prev = i, right
        icon = medals[rank] if rank < 3 else "▫️"
        board.append(f"{icon} <b>{esc(m['real_name'])}</b> ({m['avatar']} {esc(m['pseudonym'])}) — "
                     f"{right}/{total}")
    await broadcast("\n".join(board))
    await asyncio.sleep(3)

    best = scores[0][0] if scores else 0
    winners = [m for right, _, m in scores if right == best] if best > 0 else []
    if winners:
        for w in winners:
            run("UPDATE members SET crowned=1 WHERE user_id=?", w["user_id"])
        names = " and ".join(f"<b>{esc(w['real_name'])}</b>" for w in winners)
        title = "Secret Santas of the Year" if len(winners) > 1 else "Secret Santa of the Year"
        await broadcast(
            "🎆🎆🎆\n\n"
            f"👑 {names} {'are' if len(winners) > 1 else 'is'} our\n"
            f"<b>{title} {YEAR}!</b> 👑\n\n"
            f"with {best} out of {total} correct guesses. All hail the master detective"
            f"{'s' if len(winners) > 1 else ''}! 🎅\n\n"
            f"🎭 Best disguise award: <b>{esc(disguise['real_name'])}</b> "
            f"({disguise['avatar']} {esc(disguise['pseudonym'])})"
        )
    else:
        await broadcast("Nobody guessed a single elf correctly… the disguises win! 🎭🎄")
    await broadcast("The chat stays open — keep the jokes coming. /reroll is unlocked again. 🎄")


# ───────────────────────────── the relay ─────────────────────────────

CAPTION_TYPES = ("photo", "video", "animation", "document", "audio", "voice")


def record_copy(post_id, chat_id, msg_id):
    run("INSERT OR IGNORE INTO copies(post_id, chat_id, msg_id) VALUES(?,?,?)", post_id, chat_id, msg_id)


def post_of(chat_id, msg_id):
    row = q1("SELECT post_id FROM copies WHERE chat_id=? AND msg_id=?", chat_id, msg_id)
    return row["post_id"] if row else None


def copy_in(post_id, chat_id):
    row = q1("SELECT msg_id FROM copies WHERE post_id=? AND chat_id=? ORDER BY msg_id LIMIT 1",
             post_id, chat_id)
    return row["msg_id"] if row else None


async def deliver(message: Message, to: int, header: str, rp):
    """Send one member their copy of a message. Returns the new message ids."""
    if message.text:
        sent = await bot.send_message(to, f"{header}\n{message.html_text}", reply_parameters=rp)
        return [sent.message_id]

    if any(getattr(message, t) for t in CAPTION_TYPES):
        caption = header + (f"\n{message.html_text}" if message.caption else "")
        sent = await bot.copy_message(to, message.chat.id, message.message_id,
                                      caption=caption[:1024], reply_parameters=rp)
        return [sent.message_id]

    # stickers, video notes, dice, locations… can't carry a caption: name tag first
    tag = await bot.send_message(to, header, reply_parameters=rp)
    sent = await bot.copy_message(to, message.chat.id, message.message_id,
                                  reply_parameters=ReplyParameters(message_id=tag.message_id))
    return [tag.message_id, sent.message_id]


@dp.message(private)
async def relay(message: Message):
    uid = message.from_user.id
    m = member(uid)
    if not m or not m["active"]:
        return await message.answer("👋 Tap /start to join the anonymous elf chat.")

    # first message after joining = their real name
    if m["awaiting_real"] and message.text and not message.text.startswith("/"):
        name = " ".join(message.text.split())[:40]
        if real_name_taken(name, uid):
            return await message.answer("Someone already uses that name — add a last initial, e.g. <i>Anna K</i>.")
        run("UPDATE members SET real_name=?, awaiting_real=0 WHERE user_id=?", name, uid)
        await message.answer(
            f"Perfect, <tg-spoiler>{esc(name)}</tg-spoiler> 🤫 Your secret is safe.\n\n"
            "Now say hi — everything you send goes to everyone as "
            f"{plate(m)}\n\n/help shows all the tricks.")
        if game_state() == "open":
            await send_card(uid)
        return

    if message.text and message.text.startswith("/"):
        return await message.answer("Unknown command — try /help")

    if message.poll:
        return await message.answer("Polls can't be passed on anonymously, sorry! Ask in a message instead.")

    run("INSERT INTO posts(sender_id, created_at) VALUES(?,?)", uid, int(time.time()))
    post_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    record_copy(post_id, uid, message.message_id)

    reply_post = None
    if message.reply_to_message:
        reply_post = post_of(uid, message.reply_to_message.message_id)

    header = plate(m)
    delivered = 0
    for r in active_members():
        if r["user_id"] == uid:
            continue
        rp = None
        if reply_post:
            target = copy_in(reply_post, r["user_id"])
            if target:
                rp = ReplyParameters(message_id=target, allow_sending_without_reply=True)
        try:
            for mid in await deliver(message, r["user_id"], header, rp):
                record_copy(post_id, r["user_id"], mid)
            delivered += 1
        except TelegramForbiddenError:
            run("UPDATE members SET active=0 WHERE user_id=?", r["user_id"])
        except TelegramBadRequest as e:
            log.warning("relay to %s failed: %s", r["user_id"], e)
        await asyncio.sleep(0.04)

    if delivered == 0:
        await message.answer("🦗 Nobody else is here yet — share the bot link with your friends!")


# ───────────────────────────── main ─────────────────────────────

async def main():
    await bot.set_my_commands([
        BotCommand(command="help", description="How it works"),
        BotCommand(command="who", description="All elves in disguise"),
        BotCommand(command="me", description="Your current disguise"),
        BotCommand(command="reroll", description="New random name"),
        BotCommand(command="name", description="Pick your own silly name"),
        BotCommand(command="avatar", description="New emoji avatar"),
        BotCommand(command="realname", description="Set your real name for the game"),
        BotCommand(command="guess", description="Continue Guess Who cards"),
        BotCommand(command="leave", description="Leave the chat"),
    ])
    log.info("Secret Elves bot is running")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
