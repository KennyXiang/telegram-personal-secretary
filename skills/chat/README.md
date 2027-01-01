# chat

Occasional small talk started by the assistant. Off by default.

- **Permissions:** `store.own`, `store.read_all`, `notify.owner`, `llm.call`.
- Every 30 minutes a free check runs first: enabled, not paused, inside the active hours, no conversation in the last 45 minutes, no notification in the last hour, minimum gap kept. Then a dice roll sized to the daily target decides; each unanswered message halves the chance, and two in a row mean a week of silence.
- Only then is the model called, without tools. It may still decide to say nothing.
- **Rules:** no pushing of tasks, no questions about health, study or work progress, no invented experiences, no repeated topics. Asking about an important event needs the user's own words from the last three days.
- **Tools:** `pause_chat(hours)`, `resume_chat`. **Commands:** `/chat`, `/chat off`, `/chat on`.
- **Settings:** switch, hours, chats per day, minimum gap.
