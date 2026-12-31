# Obsidian

默认使用数据目录下的 obsidian/vault，也可以设置 `vault_dir` 或 SECRETARY_VAULT_DIR。同步由用户自行配置。

目录、模板和小节名在 `[skills.obsidian]` 中设置，默认值见 `config.example.toml`。接入已有的库前，先改成自己的结构。

- **写入规则**：只允许
  - `add_task`：在当天日记的待办小节（`tasks_heading`）末尾追加 `- [ ] 由助手代写：内容 ⏳ 计划 📅 截止`
  - `append_diary`：在某天日记的日记小节（`diary_heading`）末尾追加一行「由助手代写」+ 段落
  - `complete_task`：把与库中完全一致的一行 `- [ ]` 改成 `- [x] … ✅ 日期`（用户说做完了才做）
  - 当天日记不存在时按 `template` 生成。只支持 Templater 的 `<% tp.file.title %>` 和一个 `<%* … %>` 块（替换为 `nav`）；含其他 Templater 语法时改用内置格式。没有对应小节时在末尾补上。
  - 路径必须是库内 `.md`，不能是隐藏目录、`skip_dirs` 中的目录、同步冲突文件。
- **读取**：`vault.scan_tasks` 解析所有 `- [ ]` 任务（跳过代码块和 `skip_dirs`），识别 📅 ⏳ 🛫 ✅ ❌。任务编号 = 路径 + 原文的 5 位哈希，原文变了编号就变。
- **代写日记**：`diary_style` 取最近几篇用户亲笔写的日记（去掉标题、待办、链接、代码块和「由助手代写」段落，最多约 2000 字）作为风格参考，`write_diary` 的说明要求先看再写。
- **同步冲突**：两台设备同时改同一篇时 Syncthing 留下 `*.sync-conflict-*.md`。读取时跳过、不允许写；`sync_note()`（回复）、早报、管理后台和 `obsidian_status` 会提醒用户合并后删除。
- **工具**：`add_task` `list_tasks` `complete_task` `write_diary` `diary_style` `read_daily` `read_note` `search_notes` `obsidian_status`
- **命令**：`/todo`、`/todo 内容`、`/done 编号`、`/diary [日期]`

## D17 更新（覆盖上文旧默认行为）

life 通过已有日记追加操作保存分类随手记。上下文计数缓存 45 秒，操作前读取实际文件。模型写入前展示确认。

D20 起，报告或列表通过 core.reports 分段。同一事项的说明和建议保持相邻，独立事项间隔一行。
