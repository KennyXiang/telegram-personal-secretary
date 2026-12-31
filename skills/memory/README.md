# skill: memory（记忆与跟进）

- **权限**：`store.own`、`llm.call`
- **表**：`memories`、`tracks`、`track_notes`、`daily_summaries`（见 migration 0004）
- **三层**：
  1. 长期记忆 `memories`：pinned=1 的每轮对话注入系统提示（`context()`，上限约 2500 字），其余用 `recall` 按需查。
  2. 跟进事项 `tracks`：等结果的事。订阅 `mail.new` 事件，新邮件的发件人/主题/摘要命中关键词时记入 `track_notes`（source=mail），并让 mail 在推送里标「🔗 跟进：…」、把 fyi 升为 action。
  3. 每日摘要 `daily_summaries`：`memory.daily_summary`（默认 23:55）用不带工具的 LLM 压缩当天对话；最近 3 天注入每轮对话。
- **生命周期（D13）**：
  - `remember(expires=YYYY-MM-DD)`：有时效的事实到期自动归档。写入时返回字面相似的旧记忆（字符二元组重合 ≥50%），提示模型合并而不是重复（借鉴 mem0 的 ADD/UPDATE）。
  - `forget` 默认**归档**（30 天内可在后台恢复），`permanent=true` 才真删。
  - `memory.maintenance`（每晚 3:30，不调用大模型）：归档过期记忆；删除归档超过 30 天的记忆、结束超过 30 天的跟进事项、60 天前的对话摘要。
  - `memory.review`（每周日 4:00，一次大模型调用）：合并重复、归档明显过时的、给有时效的补失效日期、pin 超预算时取消 pin。保守、可恢复；有改动时通知用户（借鉴 Generative Agents 的 reflection）。
  - 其他表各自清理：todo 删完成 30 天以上的待办，core 删 30 天前的对话记录和 60 天前的审计日志，mail 本来就只留 30 天。
- **工具**：`remember` `recall(archived?)` `update_memory(expires?, restore?)` `forget(permanent?)`（>3 条需确认）`track` `update_track` `list_tracks`
- **命令**：`/memory [关键词]`、`/track`
- **种子导入**：`python -m skills.memory.seed <seed.json>`，可重复运行（已存在的跳过）。种子文件含个人资料，放 `private/`（本地）或服务器 `data/`，不进 git。
- **不记**：验证码、密码、证件号、银行账号。

## D17 更新（覆盖上文旧默认行为）

temporary 默认七天，feedback 优先注入。冻结阻止编辑、自动清理和删除，仍可检索。跟进增加分类及重要日期，邮件命中记录进展，关闭前核对。新建和更新可在后台完成。

## D18 更新

明确委托的事项若没给日期，物流退款三天、其余七天后首查。关键词关联冲突不自动归属。按钮携带记录版本，状态变更会使旧选择失效。仅用户确认结束。

D20 起，报告或列表通过 core.reports 分段。同一事项的说明和建议保持相邻，独立事项间隔一行。
