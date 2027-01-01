# obsidian

Tasks and diary in a folder of Markdown notes. Obsidian itself is not required.

- **Location:** `obsidian/vault` in the data directory, or `SECRETARY_VAULT_DIR`. Syncing is up to you.
- **Layout:** daily notes are `Daily/YYYY-MM-DD.md` with the sections `## Tasks` and `## Diary` (`## 待办` and `## 日记` in Chinese; both are recognized in either language). For another layout change the constants at the top of `vault.py`.
- **New daily notes** use `Templates/Daily.md` if it exists. Of Templater only `<% tp.file.title %>` is supported, and one `<%* … %>` block is removed; with anything else the built-in layout is used. Missing sections are added at the end.
- **Writes** are limited to three, each through a temporary file:
  - `add_task` appends `- [ ] Added by assistant: … ⏳ planned 📅 due`
  - `append_diary` appends a marked paragraph
  - `complete_task` checks off one line that still matches exactly
- Only `.md` files inside the vault, never hidden folders, `Templates/` or sync conflict copies.
- **Conflicts:** Syncthing copies (`*.sync-conflict-*.md`) are skipped, and you are told to merge and delete them.
- **Ghost-writing:** `diary_style` returns recent passages you wrote yourself, without headings, tasks, links, code or anything written by the assistant.
- **Tools:** `add_task` `list_tasks` `complete_task` `write_diary` `diary_style` `read_daily` `read_note` `search_notes` `obsidian_status`
- **Commands:** `/todo`, `/todo text`, `/done id`, `/diary [date]`
