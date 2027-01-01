# Telegram Personal Secretary

English | [中文](README.zh-CN.md)

A self-hosted, single-user assistant on Telegram, built with Python 3.12, asyncio and SQLite. It uses long polling, so no public port is needed. Tasks and diary are plain Markdown files; reminders, memories and follow-ups are in SQLite. Works in English and Chinese.

## What it does

| Send in the private chat | The assistant |
| --- | --- |
| Add "hand in the report by Friday" to my tasks | shows a preview and writes it to today's note once you confirm |
| Remind me to pick up the parcel at 9 tomorrow | sets a reminder |
| /brief | sums up tasks, reminders, follow-ups and email |
| /abilities | lists what is available with your configuration |
| /status | shows uptime, token usage and scheduled jobs |

It also takes quick notes by category and can start a chat now and then if you turn that on. Commands and permissions of each module are in [skills](skills/).

## Let an AI set it up

Paste this into a coding agent that can edit files and run commands (Claude Code, Codex, Cursor and so on). You put the keys into `.env` yourself; never send them in the conversation.

```text
Help me deploy https://github.com/KennyXiang/telegram-personal-secretary

Read AGENTS.md in the repository first and follow its steps.
- Ask me everything you need to know at once (language, time zone, model provider, whether to connect email).
- Do not ask me to send keys or passwords in this conversation. Tell me where to get each one and which line of .env it belongs in, and I will fill it in. Do not read or print .env.
- When I am done, run python -m core.check and fix things until everything passes, then start it.
- Finally, tell me how to stop, update and back it up.
```

The same works for new features:

```text
Read AGENTS.md and DESIGN.md first. I want the assistant to: [describe the feature].
Make it a new module under skills/, leave unrelated code alone, write tests and make python -m pytest -q pass.
```

## Manual setup

Needs Python 3.12.

```sh
git clone https://github.com/KennyXiang/telegram-personal-secretary.git
cd telegram-personal-secretary
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env && chmod 600 .env
cp config.example.toml config.toml
```

Keys go into `.env`, everything else into `config.toml`. Fill in the two required parts below, then check and start:

```sh
python -m core.check    # tests each service, never shows keys
python -m core.app
```

Run only one instance per Telegram token. Set your time zone under `[app]` in `config.toml`, e.g. `America/New_York`; the default is UTC.

### Language

English is the default. For Chinese set `language = "zh"` under `[app]` in `config.toml`, or send `/language zh` in the chat. This changes the interface, prompts and replies. You can switch at any time; existing tasks, diary entries and memories keep working.

### Model (required)

Any OpenAI-compatible API (`/chat/completions`) works. The model must support tool calling, otherwise tasks and reminders will not work.

| Where | What |
| --- | --- |
| `LLM_API_KEY` in `.env` | Your provider's API key. For local models that need none, enter any text |
| `[llm] base_url` in `config.toml` | The OpenAI-compatible URL from your provider's documentation, without `/chat/completions` |
| `[llm] model` in `config.toml` | The model name |
| `[llm] vision` in `config.toml` | `true` if the model accepts images; you can then send photos |

For example, Ollama on the same machine:

```toml
[llm]
base_url = "http://localhost:11434/v1"
model = "the model you pulled"
```

Inside Docker, `localhost` is the container itself; use the address of the host instead.

### Telegram (required)

1. Message [@BotFather](https://t.me/BotFather), send `/newbot`, and put the token into `TELEGRAM_BOT_TOKEN`.
2. Start the program and send your bot a message. It replies with your numeric id.
3. Put the id into `TELEGRAM_OWNER_ID` and restart. From then on it only answers you.

### Email (optional)

Read-only: it never sends, deletes or marks anything as read. A mailbox is used as soon as its two lines are filled in. The password is an app password or authorization code, not your login password.

| Mailbox | Variables in `.env` | Where to get the password |
| --- | --- | --- |
| Gmail | `GMAIL_USER`, `GMAIL_APP_PASSWORD` | Turn on 2-Step Verification, then create an [app password](https://myaccount.google.com/apppasswords) |
| iCloud | `ICLOUD_USER`, `ICLOUD_APP_PASSWORD` | Create an app-specific password at [Apple Account](https://account.apple.com). The user name is the part before the @; if that fails, try the full address |
| QQ Mail | `QQ_USER`, `QQ_AUTH_CODE` | Enable IMAP in the web settings and generate an authorization code |

For any other mailbox that allows IMAP with a password, add a line to `accounts` in `config.toml`. A second mailbox at the same provider works the same way, with its own variable names:

```toml
{ name = "work", host = "imap.example.com", user_env = "WORK_USER", pass_env = "WORK_PASSWORD" },
```

Outlook, Hotmail and Microsoft 365 only accept OAuth and are not supported yet.

### Other optional services

- **Voice transcription:** set `ASR_API_KEY` in `.env`. URL and model are under `[asr]` in `config.toml`; the API must be compatible with OpenAI's `/audio/transcriptions`.
- **Bark notifications (iOS):** set `BARK_KEY` in `.env`, then in `config.toml` change `[channels] enabled` to `["telegram", "bark"]` and `[notify] urgent` to `["bark"]`. Urgent messages then also go to Bark.

### Docker Compose

With `.env` and `config.toml` filled in:

```sh
mkdir -p data                 # on Linux it must be writable by UID 1000: sudo chown 1000 data
docker compose build
docker compose run --rm secretary python -m core.check
docker compose up -d
```

Stop with `docker compose down`. After changing `.env` or `config.toml`, run `docker compose up -d --force-recreate`.

## Persona

The persona sets the assistant's character, tone and how it addresses you. It is plain text in `prompts/en/persona.md` (`prompts/zh/persona.md` for Chinese):

```text
You are Robin, the user's personal assistant.
Character: calm, reliable, with a touch of dry humor.
Style: short sentences, conclusion first. No exclamation marks, no pleasantries.
Call the user "boss".
When the user is in a bad mood, listen first and do not rush to give advice.
```

It takes effect with the next message, no restart needed. You can also edit it on the Persona page of the dashboard; what you save there takes priority over the files, in both languages.

The persona only changes how it talks, not its permissions or confirmation steps. Keep it under about 300 words, because it is part of every conversation.

PNG or JSON character cards cannot be imported directly. Give the text of the card, together with this prompt, to any AI to convert it or write a new one:

```text
Write a persona for my personal assistant on Telegram. Plain text, no Markdown, at most 300 words.
Cover only: name, character, way of speaking, how to address me, tone when chatting and when getting things done, and what to avoid.
Start with "You are ...". No plot, scenes or sample dialogue, and do not list features.

The character I want: [describe it, or paste an existing character card]
```

## Data and permissions

- The dashboard is off by default and **has no login**. Turn it on under `[admin]` and open http://127.0.0.1:5050. In a container set its host to `0.0.0.0`, keep the loopback port mapping in Compose, and use it only on a trusted network. For remote access use an SSH tunnel.
- Database and backups are in `data/`. Notes are in `data/obsidian/vault/` by default; use `SECRETARY_VAULT_DIR` for another folder. Back up an existing vault before connecting it, see [the rules for notes](skills/obsidian/README.md).
- Telegram receives the conversation. The model provider you configure may receive conversations, memories, note excerpts and images. With voice transcription on, recordings go to the transcription provider you configure.
- With email on, part of the text of new mail is sent to the model for sorting and summaries; only the summaries are stored. See [the email module](skills/mail/README.md).
- Do not commit keys, your configuration, notes, databases or backups. The security boundaries are in [DESIGN.md](DESIGN.md).

## Tests

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Tests use a fake model and temporary data. The dashboard test needs to listen on a local port.

## License

Copyright © 2026 Telegram Personal Secretary contributors. Distributed under the [GNU General Public License, version 3 only](LICENSE) (GPL-3.0-only), without warranty.
