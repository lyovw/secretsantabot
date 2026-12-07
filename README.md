# Secret Elves 🎄: anonymous Telegram chat for 7 people

Everyone talks to the bot privately. The bot passes each message on to the other members under the sender's secret name, so nobody knows who is who.

## Joining (all with buttons)
0. **Before Start**: the empty chat shows a short intro in the person's Telegram language (set automatically when the bot starts).
1. **Language**: 🇦🇲 Հայերեն · 🇷🇺 Русский · 🇬🇧 English. A festive welcome follows in the chosen language.
2. **Secret name**: type your own, or tap **💡 Name ideas** for fun suggestions like *Disco Pickle*, *Диско-Огурчик* or *Դիսկո Վարունգ*. 🔄 shows more ideas. Names can be changed any number of times from the menu, and other members are **not** notified of a name change.
3. **Avatar**: tap one of the emojis or send **any emoji** (flags, skin tones and so on included). Two members can't have the same one.
4. **Color**: pick a heart color ❤️🧡💛💚🩵💙💜🩷🤎🖤🤍. Colors other members already use are hidden.

A **☰ Menu** button stays under the typing field and opens:
✏️ Change name · 🎭 Change avatar · 🎨 Change color · 🌐 Language · ❓ How it works

There is no list of members and no one's name is announced when they join ("✨ A new member joined the chat · 3/7"), so nicknames can't be matched to people by when they joined.

Once **7 people** have joined, the bot refuses anyone else. There is no admin.

## How messages look
```
💜 🦊 Disco Pickle 💜
┃ Who brought the fruitcake last year?
```

## What is stored (for you, the operator)
| | Where |
|---|---|
| Message text, photos, voice, files | **Nowhere**: not on disk and not in the logs |
| Links between message copies (for swipe-to-reply) | Memory only: message numbers, erased on every restart |
| Member list: Telegram user ID, current secret name, emoji, color, language | `elves.db` on the volume |
| **Identity log**: every secret-name choice and change | `identity_log.csv` on the volume |

The identity log has one line per event, with these columns:
```
time_utc, event, telegram_id, telegram_name, telegram_username, old_secret_name, new_secret_name
2026-12-08 18:02:11 UTC, chose name, 123456789, Anna K, @anna, , Foxy
2026-12-08 19:40:05 UTC, renamed,    123456789, Anna K, @anna, Foxy, Disco Pickle
```
`telegram_name` and `@username` are whatever the person has set in their Telegram profile. Members can't see this file, and the bot has no command that shows it.

**Reading the log**: install the Railway CLI, run `railway link` in a terminal and pick the project, then `railway ssh`, then `cat /data/identity_log.csv`.

**What no bot can prevent**: Telegram carries every message, and the host (Railway) runs the code. Each member's phone keeps their own chat history with the bot.

## Railway setup
1. Upload these files to a **private** GitHub repo (include `.gitignore` and `.python-version`).
2. Railway → **New Project → Deploy from GitHub repo**.
3. **Variables**:
   - `BOT_TOKEN`: from @BotFather (required)
   - `DB_PATH` = `/data/elves.db`
   - `CHAT_TITLE`: optional, shown in the menu (default "Secret Elves")
   - `MAX_MEMBERS`: optional, default `7`
4. Add a **Volume** mounted at `/data` and attach it to the service.
5. In **Deploy logs**, check for `Secret Elves bot is running (max 7 members)`.
6. Share `t.me/<your_bot_username>`.

**To start over** (free all seats and clear the identity log): delete the volume, create a new one at `/data`, then redeploy.
