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

另有分类随手记和可选的主动聊天。各模块的命令和权限见 [skills](skills/)。

## 让 AI 帮你配置

用能读写文件、运行命令的 AI 编程助手（Claude Code、Codex、Cursor 等），把下面这段发给它。密钥由你自己填进 `.env`，不要发到对话里。

```text
帮我部署 https://github.com/KennyXiang/telegram-personal-secretary

先读仓库里的 AGENTS.md，按里面的步骤做。
- 需要我决定的事（时区、用哪家模型、要不要接邮箱）一次问完。
- 密钥和密码不要让我发在对话里。告诉我去哪里申请、填到 .env 的哪一行，由我自己填。不要读取或输出 .env 的内容。
- 我填好后运行 python -m core.check，按结果修到全部通过，再启动。
- 最后告诉我怎么停止、更新和备份。
```

想调整功能，也可以直接让它改：

```text
先读 AGENTS.md 和 DESIGN.md。我想让助手：【写你要的功能】。
做成 skills/ 下的新模块，不改动无关代码，写好测试并跑通 python -m pytest -q。
```

## 手动配置

需要 Python 3.12。

```sh
git clone https://github.com/KennyXiang/telegram-personal-secretary.git
cd telegram-personal-secretary
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env && chmod 600 .env
cp config.example.toml config.toml
```

密钥写在 `.env`，其他设置写在 `config.toml`。填好下面两项必填内容，再检查并启动：

```sh
python -m core.check    # 逐项测试配置，不显示密钥
python -m core.app
```

同一个 Telegram 令牌只能运行一个实例。时区在 `config.toml` 的 `[app]` 中设置，例如 `Asia/Shanghai`，默认 UTC。

### 大模型（必填）

支持任意 OpenAI 兼容接口（`/chat/completions`）。模型必须支持工具调用，否则待办和提醒用不了。

| 位置 | 填什么 |
| --- | --- |
| `.env` 的 `LLM_API_KEY` | 服务商的 API 密钥。本地模型不需要密钥时填任意字符 |
| `config.toml` 的 `[llm] base_url` | 服务商文档里的 OpenAI 兼容地址，不含 `/chat/completions` |
| `config.toml` 的 `[llm] model` | 模型名 |
| `config.toml` 的 `[llm] vision` | 模型能看图时设为 `true`，之后可以直接发照片 |

例如本机的 Ollama：

```toml
[llm]
base_url = "http://localhost:11434/v1"
model = "你下载的模型名"
```

在 Docker 中运行时，`localhost` 指容器自己，要换成宿主机的地址。

### Telegram（必填）

1. 私聊 [@BotFather](https://t.me/BotFather)，发送 `/newbot` 创建机器人，把令牌填入 `TELEGRAM_BOT_TOKEN`。
2. 启动程序，给机器人发一条消息，它会回复你的数字 ID。
3. 把 ID 填入 `TELEGRAM_OWNER_ID`，重启。之后它只回应你。

### 邮箱（可选）

只读检查，不会发信、删信或改变已读状态。填好对应的两行就会启用，不填则跳过。密码一栏填应用专用密码或授权码，不是登录密码。

| 邮箱 | `.env` 变量 | 怎么拿到密码 |
| --- | --- | --- |
| Gmail | `GMAIL_USER`、`GMAIL_APP_PASSWORD` | 先开启两步验证，再到 [应用专用密码](https://myaccount.google.com/apppasswords) 生成 |
| iCloud | `ICLOUD_USER`、`ICLOUD_APP_PASSWORD` | 在 [Apple 账户](https://account.apple.com) 生成 App 专用密码。用户名填 @ 前面的部分，登录失败再试完整地址 |
| QQ 邮箱 | `QQ_USER`、`QQ_AUTH_CODE` | 网页版设置中开启 IMAP 服务，生成授权码 |

其他支持 IMAP 密码登录的邮箱，在 `config.toml` 的 `accounts` 里照格式加一行。同一服务的第二个邮箱也这样加，换一组变量名即可：

```toml
{ name = "work", host = "imap.example.com", user_env = "WORK_USER", pass_env = "WORK_PASSWORD" },
```

Outlook、Hotmail 和 Microsoft 365 只接受 OAuth 登录，暂不支持。

### 其他可选服务

- **语音转写：** 在 `.env` 填 `ASR_API_KEY`，接口地址和模型在 `config.toml` 的 `[asr]` 中设置，需兼容 OpenAI 的 `/audio/transcriptions`。
- **Bark 推送（iOS）：** 在 `.env` 填 `BARK_KEY`，再把 `config.toml` 的 `[channels] enabled` 改为 `["telegram", "bark"]`，`[notify] urgent` 改为 `["bark"]`。紧急通知会同时发到 Bark。

### Docker Compose

填好 `.env` 和 `config.toml` 后：

```sh
mkdir -p data                 # Linux 上需让 UID 1000 可写：sudo chown 1000 data
docker compose build
docker compose run --rm secretary python -m core.check
docker compose up -d
```

停止用 `docker compose down`。修改 `.env` 或 `config.toml` 后运行 `docker compose up -d --force-recreate`。

## 角色卡

角色卡决定助手的性格、语气和称呼，写在 `prompts/persona.md`，就是一段普通文字：

```text
你叫小岚，是用户的私人助理。
性格：冷静、可靠，偶尔带一点冷幽默。
说话方式：短句，先说结论。不用感叹号，不说客套话。
称呼用户为「老板」。
用户心情不好时，先听，不急着给建议。
```

直接运行时，保存后下一条消息生效；Docker 中用 `docker compose restart` 生效。也可以在管理后台的「人格」页编辑，那里保存的内容优先于文件。

角色卡只影响说话方式，不会改变权限和确认步骤。建议控制在 500 字以内，因为每次对话都会带上。

不支持直接导入 PNG 或 JSON 角色卡。可以把角色卡的文字内容和下面这段一起发给任意 AI 来转换或新写：

```text
帮我写一份 Telegram 私人助理的角色卡，输出纯文本，不要 Markdown，500 字以内。
只写：名字、性格、说话方式、怎么称呼我、闲聊时和办事时分别是什么语气、不要做什么。
用「你是……」开头。不要写剧情、场景、示例对话，也不要写它有哪些功能。

我想要的角色：【描述，或粘贴现有角色卡的内容】
```

## 数据和权限

- 管理后台默认关闭，**没有独立登录验证**。本机可在 `[admin]` 开启，访问 http://127.0.0.1:5050 。容器中需将内部 host 改为 `0.0.0.0`，保留 Compose 的宿主机回环绑定，仅在可信网络中使用。远程访问请用 SSH 隧道。
- 数据库和备份在 `data/`。默认笔记目录为 `data/obsidian/vault/`，可通过 `SECRETARY_VAULT_DIR` 指定独立目录。首次接入已有库前先备份，详见 [笔记规则](skills/obsidian/README.md)。
- Telegram 接收聊天内容。你配置的模型服务可能收到对话、记忆、笔记片段和图片。启用语音转写后，音频会发送给你配置的转写服务。
- 启用邮箱后，新邮件的部分正文会发送给模型做分类和摘要，本地只保存摘要。详见 [邮件模块](skills/mail/README.md)。
- 不要提交密钥、实际配置、笔记、数据库或备份。权限边界见 [DESIGN.md](DESIGN.md)。

## 测试

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

测试使用模拟模型和临时数据。管理后台测试需要允许监听本机回环端口。

## License

Copyright © 2026 Telegram Personal Secretary contributors. Distributed under the [GNU General Public License, version 3 only](LICENSE) (GPL-3.0-only), without warranty.
