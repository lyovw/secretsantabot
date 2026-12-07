# Secret Elves 🎄: anonymous Telegram chat for 7 people

Everyone talks to the bot privately. The bot passes each message on to the other members under the sender's secret name, so nobody knows who is who.

## Joining (all with buttons)
0. **Before Start**: the empty chat shows a short intro in the person's Telegram language (set automatically when the bot starts).
1. **Language**: 🇦🇲 Հայերեն · 🇷🇺 Русский · 🇬🇧 English. A festive welcome and the 🔒 privacy section follow in the chosen language.
2. **Secret name**: type your own, or tap **💡 Name ideas** for fun suggestions like *Disco Pickle*, *Диско-Огурчик* or *Դիսկո Վարունգ*. 🔄 shows more ideas. A ⚠️ warning asks them to confirm: the name can be changed **only once** later. After that one change it's locked, and the menu shows 🔒 Name is final.
3. **Avatar**: tap one of the emojis or send **any emoji** (flags, skin tones and so on included). Two members can't have the same one.
4. **Color**: pick a heart color ❤️🧡💛💚🩵💙💜🩷🤎🖤🤍. Colors other members already use are hidden.

A **☰ Menu** button stays under the typing field and opens:
👥 Members · ❓ How it works · ✏️ Change name · 🎭 Change avatar · 🎨 Change color · 🌐 Language · 🔒 Privacy

Once **7 people** have joined, the bot refuses anyone else. There is no admin.

## How messages look
```
💜 🦊 Disco Pickle 💜
┃ Who brought the fruitcake last year?
```

## Privacy: what is and isn't stored
| | Stored? |
|---|---|
| Message text, photos, voice, files | **Never**, not on disk and not in logs |
| Who sent which message | **Never** |
| Links between copies (used for swipe-to-reply) | Memory only: message numbers, no content and no sender. The last 3,000 messages at most, erased on every restart |
| Member list: Telegram user ID, secret name, emoji, color, language | Yes. The bot needs it to deliver messages and keep seats after a restart |

When this version starts, it permanently erases everything older versions stored (message links, real names from the old game) and compacts the database file.

**What no bot can prevent:**
- **Telegram** carries every message, so Telegram's servers see them. Chats with bots are never end-to-end encrypted.
- **The host** (Railway) runs the code, so the messages pass through its computer's memory while being relayed. This code doesn't save or print them. But anyone with access to the Railway account, or with the bot token, could deploy different code that does.
- **Each member's phone** keeps their own chat history with the bot, like any Telegram chat.

To take Railway out of the picture, run the bot on a computer you own (a laptop or Raspberry Pi at home).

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

**To start over** (free all seats): delete the volume, create a new one at `/data`, then redeploy.
