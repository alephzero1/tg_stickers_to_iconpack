# Sticker → DLL Bot

[Русский](README.md) | **English**

A Telegram bot that turns a sticker pack into a DLL file with Windows icons.

The bot's messages are in Russian.

## Features

- Accepts a sticker pack link, its name, or any sticker from it
- Each icon includes 256, 128, 64, 48, 32 and 16 px sizes
- Uses the static thumbnail for animated and video stickers (may look blurry)
- Fits non-square stickers into a transparent square without stretching

## Requirements

- Python 3.10 or newer
- A bot token from [@BotFather](https://t.me/BotFather)
- Memory: 512 MB or more is recommended

## Run locally

```bash
git clone https://github.com/AlephZero1/tg_stickers_to_iconpack.git
cd REPO
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file next to `bot.py`:

```
BOT_TOKEN=your_token
```

Start the bot:

```bash
python bot.py
```

## Run on Pterodactyl

You need a server with a Python egg. Field names may differ between eggs.

1. Fill in the **Startup** tab:

   | Field | Value |
   |---|---|
   | Git Repo Address | `https://github.com/AlephZero1/tg_stickers_to_iconpack.git` |
   | Git Branch | `main` |
   | Auto Update | `1` |
   | User Uploaded Files | `0` |
   | Py file | `bot.py` |
   | Requirements file | `requirements.txt` |

2. Click **Settings → Reinstall Server**. Back up any files you need first.
3. In **File Manager**, create `.env` containing `BOT_TOKEN=your_token`.
4. Start the server.

For a private fork, also set Git Username and Git Access Token (Contents: Read-only is enough).

## Usage

1. Send the bot a link like `https://t.me/addstickers/PackName`, or a sticker (then press «Собрать DLL», "Build DLL").
2. Download the file and keep it somewhere permanent.
3. Open folder or shortcut properties → **Change Icon** → **Browse** → select the DLL.

## Project structure

| File | Purpose |
|---|---|
| `bot.py` | Telegram handling |
| `dll_builder.py` | Icon rendering and DLL building |

## Limitations

- One build runs at a time; others wait in a queue
- The DLL sent by the bot is limited to 50 MB
- Designed for a small number of users: there are no per-user limits

Please respect the rights of sticker authors.

## Support

If you find the bot useful, give the repository a ⭐

## License

[MIT](LICENSE)
