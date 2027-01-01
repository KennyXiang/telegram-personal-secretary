# mail

Checks mailboxes over read-only IMAP, sorts and summarizes new mail, and pushes what matters. Setup is described in the [README](../../README.md#email-optional).

- **Permissions:** `store.own`, `notify.owner`, `mail.read`, `llm.call`.
- **Table:** `mails`, kept for 30 days. The text of an email is never stored.
- **Read-only:** `EXAMINE` and `BODY.PEEK`, so not even the read flag changes. At most 30 emails per run, oldest first; the first run looks at the last 24 hours and pushes nothing.
- **Steps:** obvious bulk mail is ignored without a model call, unless it matches a VIP, keyword, receipt or delivery. The rest goes to the model without tools for a class (urgent, action, fyi, ignore), an `important` flag, a summary and a suggestion. If the model fails, the mail is tried again.
- **Pushes:** urgent and important mail at once. With merged notifications (the default), other mail waits for the morning brief and evening summary; otherwise `push_action` and `push_fyi` decide. Tasks are only created when you press the button.
- **Tools:** `mail_digest`, `mail_search`, `mail_check_now`. They return summaries, never the original text.
- **Commands:** `/mail`, `/mail all`.
- **Settings:** `accounts`, `vip_senders`, `urgent_keywords`, `check_cron`, `push_action`, `push_fyi`.
