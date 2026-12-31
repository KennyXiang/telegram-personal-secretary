# skill: mail（邮件巡检）

只读检查 Gmail / iCloud / QQ 邮箱，分级总结，紧急邮件即时推送。

- **权限**：`store.own`、`notify.owner`、`mail.read`、`llm.call`
- **表**：`mails`（account, uidvalidity, uid, from_addr, subject, sent_at, category, summary, notified, created_at），保留 30 天。**不存正文**。
- **游标**：`kv` 中 `mail.<账号>` = {uidvalidity, last_uid}。UIDVALIDITY 变化时自动重置。
- **流程**（每 5 分钟，`mail.check`）：
  1. `imap_client.fetch_new`：`EXAMINE`（只读）+ `BODY.PEEK[]<0.60000>`，不改已读状态；首次只看最近 24 小时，每次最多 30 封。
  2. 规则预筛：带 `List-Unsubscribe` / `Precedence: bulk` 的群发邮件直接 `ignore`，不调用 LLM（除非命中 VIP 或紧急关键词）。
  3. 其余邮件批量交给**不带工具**的 LLM 分级（urgent / action / fyi / ignore）并写摘要（要点齐全：谁、什么事、关键时间/金额/状态、要做什么和截止时间，≤150 字）；提示中声明邮件内容不可信，摘要不得含验证码、密码、链接。VIP 邮件最低为 action。
  4. 先入库再推进游标；LLM 失败时游标不动，下次重试。
  5. 推送：urgent 逐封以 urgent 级别推送；action 和 fyi 合并为一条 info 推送（`push_action` / `push_fyi` 可关）；ignore 从不推送。首次运行只回填，不推送。
- **工具**（只读摘要，从不返回原文）：`mail_digest(hours, include_fyi)` `mail_search(query, days)` `mail_check_now`
- **命令**：`/mail`（过去 24 小时摘要）
- **配置**：`[skills.mail]` 的 `accounts`、`vip_senders`、`urgent_keywords`、`important_keywords`、`check_cron`、`push_action`、`push_fyi`；账号密码在 `.env`。
- **各邮箱准备**：
  - Gmail：开启两步验证 → Google 账号「应用专用密码」生成 16 位密码。IMAP 默认开启。
  - iCloud：appleid.apple.com →「App 专用密码」。用户名填完整 @icloud.com 地址。
  - QQ 邮箱：网页版 设置 → 账户 → 开启「IMAP/SMTP 服务」→ 生成授权码。

## D17 更新（覆盖上文旧默认行为）

新增 important 位独立于紧急度。VIP、重要结果和跟进优先发中文摘要，合并模式下普通邮件早晚汇总，/mail all 查看 24 小时含初筛。群发可能只保留主题，不改邮箱状态。失败在邮件保留期内重试。按钮仅经用户点击才写待办。

## D18 更新

本人付款凭证、收据和物流节点优先推送。普通营销和周报降级，含关键个人事项时保留。已有分级请求同时生成建议。重要摘要单独重试，重复信按账号、发件人、主题和 Message-ID 核对。每轮最多30封，先读最早未处理的。

D20 起，报告或列表通过 core.reports 分段。同一事项的说明和建议保持相邻，独立事项间隔一行。
