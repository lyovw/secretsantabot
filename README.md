# Secret Elves 🎄 — anonymous Telegram chat + Guess Who game

## 1. Create the bot (2 minutes)
1. In Telegram, open **@BotFather** → `/newbot` → pick a name (e.g. *Secret Elves*) and a username ending in `bot`.
2. Copy the **token** it gives you.
3. Optional polish in BotFather: `/setuserpic` (bot avatar), `/setdescription` (text people see before pressing Start).

## 2. Run it
Needs Python 3.10+.

```bash
pip install -r requirements.txt
export BOT_TOKEN="123456:ABC..."         # from BotFather
export CHAT_TITLE="Secret Elves"          # optional
export ADMIN_IDS="111111111"              # optional — your Telegram ID (send /myid to the bot)
python bot.py
```

If `ADMIN_IDS` is not set, **the first person who presses Start becomes the admin**. So press Start yourself before you share the link.

The bot only works while this script is running. For the whole season, run it on an always-on machine,
e.g. a cheap VPS, Railway, Fly.io or a Raspberry Pi. Data is kept in `elves.db` (SQLite) next to the script.

## 3. Invite people
Share `https://t.me/<your_bot_username>`. Each person taps **Start** and gets a silly name plus an emoji avatar,
then types their real first name. The real name stays secret until the reveal.

## How the chat works
- Everything sent to the bot is passed on to everyone else as `🐧 Captain Gingerbread: …`.
- Text formatting, spoilers, photos, GIFs, voice notes, stickers and files all work.
- Swipe-to-reply threads correctly for every member.
- `/reroll`, `/name`, `/avatar` change your disguise, and everyone sees the rename.

## Guess Who → Secret Santa of the Year 👑
| Step | Who | Command |
|---|---|---|
| Open the round. Names freeze, and each person gets one card per other elf with buttons of real names | admin | `/guessgame` |
| Tap a name on each card. Tap another to change your mind. `/guess` resends the next card | everyone | buttons / `/guess` |
| See who has finished | admin | `/progress` |
| Dramatic reveal: every mask comes off one by one, then the leaderboard, a 👑 crown for the winner(s), and a "best disguise" award | admin | `/reveal` |
| Start over | admin | `/resetgame` |

The winner keeps a 👑 next to their name in the chat afterwards. Ties produce co-winners.

## Privacy note
Whoever runs the bot can read the database and see who is who. Tell your group that it's you. 🙂
