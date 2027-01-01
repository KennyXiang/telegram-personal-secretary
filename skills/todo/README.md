# todo

Reminders at a set time, one-off or repeating. The tasks themselves live in the notes (`skills/obsidian`).

- **Permissions:** `store.own`, `notify.owner`. **Table:** `todos` (the name is historical).
- **Tools:** `add_reminder` `list_reminders` `cancel_reminder` `update_reminder` `delete_reminder`. Deleting more than three at once needs confirmation.
- **Command:** `/remind`
- Due reminders are pushed every minute as urgent. Ones missed while the program was down are sent afterwards and marked as late. Finished ones are deleted after 30 days.
