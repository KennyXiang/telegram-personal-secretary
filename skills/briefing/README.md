# briefing

- **Permissions:** `store.read_all`, `notify.owner`. No tables, no model calls: it still works when the model is down or over budget.
- **Morning** (`[skills.briefing] cron`, default 8:00): what to do first, overdue and due tasks, reminders, follow-ups due for a check, and email that needs action with a suggested next step.
- **Evening** (18:00): only if there is unreported email.
- At most four follow-ups per brief. After each check the interval grows to 3, 7, 14 and 30 days; nothing advances if the message was not delivered.
- **Command:** `/brief`, the full view right now.
