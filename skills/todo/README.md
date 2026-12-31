# skill: todo（到点提醒）

待办本身记在 Obsidian（见 `skills/obsidian`）。这个 skill 只负责「几点提醒我」：一次性或周期性的推送。

- **权限**：`store.own`、`notify.owner`
- **表**：`todos`（历史原因沿用此名）
  - `remind_at` 下一次提醒时间（UTC ISO）、`repeat_cron` 周期（用户时区 cron）、`status` open|done、`note`
  - `due_at`、`auto_done` 是旧字段，不再使用
- **工具**：`add_reminder` `list_reminders` `cancel_reminder` `update_reminder` `delete_reminder`
  - `delete_reminder` 一次超过 3 条时返回 `needs_confirmation`，用户确认后才以 `confirm=true` 执行。
- **命令**：`/remind`（列出待响的提醒）
- **定时任务**：`todo.fire_reminders` 每分钟推送到期提醒（urgent 级别）。一次性提醒响完即结束；周期提醒按 cron 算下一次。停机期间错过的提醒恢复后补发并注明"迟到了"。`todo.cleanup` 每晚删除 30 天前结束的提醒。

D20 起，报告或列表通过 core.reports 分段。同一事项的说明和建议保持相邻，独立事项间隔一行。
