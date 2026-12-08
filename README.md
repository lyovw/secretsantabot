# Secret Elves 🎄: anonymous Telegram chat for 7 people

Everyone talks to the bot privately. The bot passes each message on to the other members under the sender's secret name, so nobody knows who is who.

## Joining (all with buttons)
0. **Before Start**: the empty chat shows a short intro in the person's Telegram language (set automatically when the bot starts).
1. **Language**: 🇦🇲 Հայերեն · 🇷🇺 Русский · 🇬🇧 English. A festive welcome follows in the chosen language.
2. **Secret name**: type your own, or tap **💡 Name ideas** for fun suggestions like *Disco Pickle*, *Диско-Огурчик* or *Դիսկո Վարունգ*. That's it, you're in.

Two buttons stay under the typing field:
- **🕶 Anonymous message**: the next message (text, photo, voice, anything) is delivered with **no name at all**. Each reader sees it labelled "🕶 Anonymous" in their own language, and the sender gets "🕶 Sent anonymously". After that one message, everything goes back to normal. `/anon` does the same.
- **☰ Menu**: 🕶 Anonymous message · ✏️ Change name · 🌐 Language · ❓ How it works

Names may contain emojis, e.g. *Disco Pickle 🥒* (2–24 characters, unique).

- Names can be changed any number of times, and **nobody is told**. The colored dot changes too, so nothing links an old name to a new one.
- There is no list of members, and join notices don't show names ("✨ A new member joined the chat · 3/7").
- Once **7 people** have joined, the bot refuses anyone else.

## How messages look
Like a message in a Telegram group: the sender's name tag on top, the message right under it.

🟣 **Disco Pickle**
Who brought the fruitcake last year?

Each member gets a random colored dot (🔴🟠🟡🟢🔵🟣🟤⚫⚪, no two members share one). The dot changes to a new random color with every rename, so it never links an old name to a new one. Photos, voice notes, files and GIFs carry the name tag in their caption. Stickers and round videos come right after the name tag. Swipe-to-reply threads correctly for everyone.

## What is stored (for you, the operator)
| | Where |
|---|---|
| Normal messages (text, photos, voice, files) | **Nowhere**: not on disk and not in the logs |
| Links between message copies (for swipe-to-reply) | Memory only: message numbers, erased on every restart |
| Member list: Telegram user ID, current secret name, color dot, language | `elves.db` on the volume |
| **Name log**: every secret-name choice and change | `identity_log.csv` on the volume + Railway Deploy Logs |
| **Anonymous-message log**: every 🕶 message with its real sender | `anonymous_log.csv` on the volume + Railway Deploy Logs |

`identity_log.csv`:
```
time_utc, event, telegram_id, telegram_name, telegram_username, old_secret_name, new_secret_name
2026-12-08 18:02:11 UTC, chose name, 123456789, Anna K, @anna, , Disco Pickle 🥒
2026-12-08 19:40:05 UTC, renamed,    123456789, Anna K, @anna, Disco Pickle 🥒, Night Owl
```
`anonymous_log.csv`:
```
time_utc, telegram_id, telegram_name, telegram_username, secret_name, type, text
2026-12-08 20:15:42 UTC, 123456789, Anna K, @anna, Night Owl, text, Who ate my cookies?
```
`telegram_name` and `@username` are whatever the person has set in their Telegram profile. For photos, voice messages and other media, only the type and caption are logged, not the file itself. Members can't see either file, and the bot has no command that shows them.

**Reading the logs**
- **Quickest**: Railway, then your service, then **Deploy Logs**. Search for `NAME |` or `ANON |`. Railway keeps these for a limited time and they reset per deployment, so the files are the permanent record.
- **Full files**: install the Railway CLI, run `railway link` (pick the project), then `railway ssh`, then `cat /data/identity_log.csv` or `cat /data/anonymous_log.csv`.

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

**To start over** (free all seats and clear both logs): delete the volume, create a new one at `/data`, then redeploy.
