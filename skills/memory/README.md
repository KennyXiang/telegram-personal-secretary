# memory

Long-term memory, follow-ups and daily summaries.

- **Permissions:** `store.own`, `llm.call`, `notify.owner`. **Tables:** `memories`, `tracks`, `track_notes`, `daily_summaries`.
- **Memories:** pinned ones are part of every conversation (up to 2500 characters), the rest are looked up with `recall`. `expires` archives them on that date; `temporary` lasts seven days. Forgetting archives for 30 days; frozen memories cannot be changed or expire. Similar entries are reported so that they get merged.
- **Follow-ups:** things whose outcome matters. New mail matching a keyword is added to the progress as a hint; if two follow-ups match equally, neither is chosen. Without a date the first check is after three days for deliveries and refunds, seven otherwise. Only the user closes one.
- **Daily summary** (23:55): one model call without tools; the last three days are part of each conversation.
- **Nightly cleanup** (3:30, no model call) and **weekly review** (Sunday 4:00, one model call): merge duplicates, archive outdated entries. Everything can be restored for 30 days.
- **Commands:** `/memory [keyword]`, `/track`.
- **Import:** `python -m skills.memory.seed seed.json` loads prepared memories, follow-ups and reminders; the format is in `seed.py`. Keep the file out of git.
- Never stored: verification codes, passwords, ID numbers, bank accounts.
