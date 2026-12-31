# Telegram Personal Secretary

A self-hosted, single-user Telegram assistant built with Python 3.12, asyncio and SQLite. It keeps tasks in Markdown, schedules reminders and can summarize incoming mail. The default conversation and dashboard language is Simplified Chinese.

一个可自托管的单用户 Telegram 助手。用长轮询接收消息，无需开放公网端口。待办和日记保存在 Markdown 文件中，提醒、记忆和跟进事项保存在 SQLite 中。

## 从一条消息开始

| 在私聊中发送 | 助手会做什么 |
| --- | --- |
| 帮我把周五前交报告加到待办 | 先展示预览，确认后写入当天笔记 |
| 明早九点提醒我取包裹 | 创建定时提醒 |
| /brief | 汇总待办、提醒、跟进和邮件 |
| /abilities | 根据当前配置列出可用功能和限制 |
| /status | 查看运行状态、模型用量和定时任务 |

另有健身记录、分类随手记和可选的主动聊天。各模块的命令和权限见 [skills](skills/)。

## 本地试用

在全新目录中运行。只试用命令时可以不填密钥。

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
SECRETARY_DRY_RUN=1 python -m core.app
```

输入 `/abilities` 或 `/status`，按 Ctrl+C 退出。终端模式只替换消息渠道，仍会读本地配置、写数据并执行定时任务。已有密钥时可能会调用外部服务。

## 连接 Telegram

```sh
cp .env.example .env
chmod 600 .env
cp config.example.toml config.toml
```

1. 用 Telegram 的 @BotFather 创建机器人，将令牌填入 `TELEGRAM_BOT_TOKEN`。将自己的数字用户 ID 填入 `TELEGRAM_OWNER_ID`。如果不知道 ID，可先留空启动，私聊机器人获取自己的 ID，填好后重启。
2. 自然语言对话需要 `DEEPSEEK_API_KEY`。在 `config.toml` 中确认模型名可用于你的账户，并设置 `[app].tz`，例如 `Asia/Shanghai`。默认为 UTC。
3. 运行 `python -m core.app`，私聊发送 `/status`。同一令牌只运行一个轮询实例。

### Docker Compose

完成上面的配置后，也可使用 `docker compose up -d --build`。先创建 `data/` 并确保容器用户 UID 1000 可写。用 `docker compose down` 停止服务。修改环境变量后重新创建容器。

## 数据和权限

- 管理后台默认关闭，**没有独立登录验证**。本机可在 `[admin]` 开启，访问 http://127.0.0.1:5050 。容器中需将内部 host 改为 `0.0.0.0`，保留 Compose 的宿主机回环绑定，仅在可信网络中使用。远程访问请用 SSH 隧道。
- 数据库和备份在 `data/`。默认笔记目录为 `data/obsidian/vault/`，可通过 `SECRETARY_VAULT_DIR` 指定独立目录。首次接入已有库前先备份，详见 [笔记规则](skills/obsidian/README.md)。
- Telegram 接收聊天内容。模型服务可能收到对话、记忆、笔记片段和图片。可选的语音转写会把音频发送给 OpenAI，需另配 `SECRETARY_ASR_KEY`。
- 邮箱默认没有凭据。启用后通过只读 IMAP 检查新邮件，部分正文会发送给模型做无工具分类和摘要。请使用应用专用密码，详见 [邮件模块](skills/mail/README.md)。
- 不要提交密钥、实际配置、笔记、数据库或备份。权限边界见 [DESIGN.md](DESIGN.md)。

## 测试

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

测试使用模拟模型和临时数据。管理后台测试需要允许监听本机回环端口。

## License

Copyright © 2026 Telegram Personal Secretary contributors. Distributed under the [GNU General Public License, version 3 only](LICENSE) (GPL-3.0-only), without warranty.
