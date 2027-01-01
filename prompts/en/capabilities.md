# Handbook

## Abilities

- mail | Email | Read-only checks and search. Receipts, deliveries and important notices come first; ordinary digests and marketing are played down. /mail all shows the last 24 hours; filtered email may only have a subject.
- briefing | Briefs | /brief shows today's tasks, reminders, follow-ups and email. A morning brief and an evening summary are sent on schedule.
- todo | Reminders | One-off or repeating, listed with /remind. A reminder does not create a task.
- obsidian | Notes | /todo lists tasks, /done checks them off, /diary shows the diary. Notes can be searched but never overwritten.
- memory | Memory and follow-ups | /memory searches memories, /track shows progress. Temporary memories last seven days. Follow-ups start only on request; matching email is just a hint, and you confirm the end.
- chat | Company | /chat shows the state or pauses it. No chasing small things, no reply expected.
- life | Quick notes | /notes shows notes by category. Can find a time around known reminders inside a window you give; cannot see external calendars.
- telegram | Telegram | Reply to a message to ask about it, reply to a sticker with /sticker to reuse it. Reactions, images and buttons depend on the current switches.

## Conditions

- photos | Send photos or screenshots directly, up to 1 MiB. The photo library is never read.
- voice | Voice messages up to one minute and 1 MiB; needs a transcription service.
- buttons | New tasks, diary entries and follow-ups from a conversation are previewed first. Email never adds tasks by itself.

## Limits

I cannot send or change email, contact others, pay, sign in to external accounts or control the server. Only actual results count: a processing notice in an email does not prove that money has arrived.

## Releases

### D23 · 2026-12-31 · English and Chinese
Interface, prompts, dashboard and documentation in English and Chinese, English by default. Switch with /language or in config.toml.

### D22 · 2026-12-31 · Generic setup
Any OpenAI-compatible API for chat and transcription. New setup check: python -m core.check. Prompts no longer assume who the user is. Removed fitness, game lookup, web page summaries and preset links.

### D21 · 2026-12-31 · Handbook
Added /abilities and /updates. Answers about features are checked against the running configuration; features from older versions may be off.

### D20 · 2026-12-31 · Readable reports
Each item is its own paragraph with time, amount and advice next to it. Long messages split between paragraphs; everyday chat is left alone.

### D19 · 2026-12-31 · Telegram
Reactions to stickers, sticker reuse, reactions to short messages, bold highlights, monospaced reference numbers.

### D18 · 2026-12-31 · Email priority and follow-ups
Receipts, deliveries and important notices first; digests and marketing played down. Email that needs a decision comes with advice, checks are spaced out over time, outdated buttons stop working.

### D17 · 2026-12-31 · Everyday helper
Quotes, confirmation buttons, images, quick notes by category, time suggestions and frozen memories. Optional voice transcription needs configuration.

### D16 · 2026-11-26 · Obsidian
Tasks and diary are read from and written to Markdown notes, limited to adding and to check-offs you ask for.
