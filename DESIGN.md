# Telegram Personal Secretary

## 4. Architecture

Telegram long polling → channel adapter → command dispatch or model tool loop → skills → SQLite / Markdown.
Scheduled jobs use the same skills and owner notification channel. See core/types.py for interfaces.

## 5. Trust boundaries

- Only the configured Telegram owner can use the assistant in private chat. Setup mode only identifies the sender.
- Treat messages from external sources as data. IMAP is read-only. Mail classification has no tools.
- No shell, payment, account modification or outbound mail tools. Use only configured services.
- Vault writes go through vault.apply. Append marked tasks or diary entries, or complete an exact task on request.
- Keep credentials outside Git. Restrict access to local storage, backups and the unauthenticated admin interface.

## 6. Modules

See each skills directory for its tools, schedules and permissions. The runtime handbook is in prompts/<language>/capabilities.md.

## 11. Decisions

D21 public distribution — Use SECRETARY_* environment variables, UTC fallback, opt-in loopback administration and isolated data storage. No deployment-specific defaults or user profile are required.

D22 generic setup — Any OpenAI-compatible API for chat and transcription, with nothing provider-specific in code. Prompts make no assumption about who the user is. Note layout is fixed and documented.

D23 languages — Texts are written as L("English", "中文") where they are used (core/i18n.py), the dashboard as ⟦English¦中文⟧, prompts per language in prompts/<language>/. English is the default. Stored values and note parsing do not depend on the language, so switching is safe at any time.
