"""Runtime settings editable from the admin UI. Stored in kv as "settings.<key>"; config.toml values are
the defaults. Read them at use time (not at startup) so changes apply without a restart.

To add a setting: add an entry to SETTINGS, read it with settings.get(store, key, default) where it is used.
"""
from __future__ import annotations

from typing import Any

from core.i18n import L
from core.store import Store

Text = tuple[str, str]  # (English, 中文)

# key → (label, type, help). type: text | int | float | bool | cron | list | longtext | language
SETTINGS: dict[str, tuple[Text, str, Text]] = {
    "language": (("Language", "语言"), "language",
                 ("Interface, prompts and replies. Also /language en or /language zh in the chat.",
                  "界面、提示词和回复的语言，也可在聊天中发 /language en 或 /language zh。")),
    "persona": (("Persona", "角色卡"), "longtext",
                ("Character and way of speaking, part of every conversation. Empty = the persona.md file.",
                 "助手的性格和说话方式，会放进每次对话的系统提示。留空则使用 persona.md 文件。")),
    "llm.model": (("Model", "模型"), "text",
                  ("A model name your API supports. Empty = the value in config.toml.",
                   "接口支持的模型名，留空则使用 config.toml 中的值")),
    "llm.daily_token_limit": (("Daily token limit", "每日 token 上限"), "int",
                              ("Beyond this only commands work for the rest of the day", "超过后当天只响应快捷命令")),
    "mail.vip_senders": (("VIP senders", "VIP 发件人"), "list",
                         ("Email from addresses containing one of these is at least \"action needed\". One per line.",
                          "地址包含这些字符串的邮件至少算「需处理」，每行一个")),
    "mail.push_action": (("Push \"action needed\" email", "推送「需处理」邮件"), "bool",
                         ("Applies when merged notifications are off; urgent and important email is always sent",
                          "关闭合并通知后生效，紧急及重要邮件始终及时发")),
    "mail.push_fyi": (("Push \"for information\" email", "推送「可浏览」邮件"), "bool",
                      ("Applies when merged notifications are off; you can always see it with /mail",
                       "关闭合并通知后生效，普通通知仍可在 /mail 查看")),
    "cron.mail.check": (("Email check", "邮件检查频率"), "cron",
                        ("Cron expression in your time zone, default every 5 minutes", "cron 表达式（配置时区），默认每 5 分钟")),
    "cron.briefing.evening": (("Evening email summary", "傍晚邮件小结"), "cron",
                              ("Only sent when there is new email, default 18:00", "有新邮件才发，默认 18:00")),
    "cron.briefing.morning": (("Morning brief", "早报时间"), "cron", ("Cron expression, default 8:00", "cron 表达式，默认每天 8:00")),
    "cron.memory.daily_summary": (("Daily conversation summary", "每日对话摘要时间"), "cron",
                                  ("Cron expression, default 23:55", "cron 表达式，默认 23:55")),
    "chat.enabled": (("Proactive chat", "主动聊天"), "bool",
                     ("The assistant occasionally starts a bit of small talk", "助手偶尔主动找你聊几句日常")),
    "chat.hours": (("Proactive chat hours", "主动聊天时段"), "text",
                   ("Only within these hours, format 9-22 (your time zone, end not included)",
                    "只在这个时段内主动开口，格式 9-22（配置时区，前闭后开）")),
    "chat.daily_target": (("Chats per day", "每天大约几次"), "float",
                          ("An average; the actual number is random and drops when you do not reply",
                           "期望值，实际随机；你没回复时会自动减少")),
    "chat.min_gap_hours": (("Minimum hours between chats", "两次主动聊天最少间隔（小时）"), "int",
                           ("Keeps them from bunching up", "避免扎堆")),
    "cron.memory.maintenance": (("Memory cleanup", "记忆清理时间"), "cron",
                                ("Nightly: archives expired memories and deletes old data, no model call",
                                 "每晚归档过期记忆、清掉旧数据，不调用大模型")),
    "cron.memory.review": (("Memory review", "记忆整理时间"), "cron",
                           ("Weekly: merges duplicates and archives outdated memories (one model call)",
                            "每周一次：合并重复、归档过时记忆（调用一次大模型）")),
}


def get(store: Store, key: str, default: Any = None) -> Any:
    v = store.kv_get(f"settings.{key}")
    return default if v is None or v == "" else v


def put(store: Store, key: str, value: Any) -> None:
    if key not in SETTINGS:
        raise KeyError(key)
    if value is None or value == "":
        store.execute("DELETE FROM kv WHERE key=?", (f"settings.{key}",))
    else:
        store.kv_set(f"settings.{key}", value)


def label(key: str) -> str:
    return L(*SETTINGS[key][0])


def help_text(key: str) -> str:
    return L(*SETTINGS[key][2])


FEATURES: dict[str, tuple[Text, Text]] = {
    "quiet": (("Merged notifications", "合并通知"),
              ("Memory reviews join the morning brief, ordinary email is summarized morning and evening, important email is sent at once",
               "记忆整理并入早报，普通邮件早晚汇总，重要邮件即时摘要")),
    "focus": (("Compact morning brief", "精简早报"),
              ("Highlights deadlines, plans and follow-ups; /brief still shows everything", "突出截止、计划和跟进，/brief 仍可查详情")),
    "recall": (("Related memories", "关联记忆"),
               ("Adds up to three matching memories to a conversation", "仅在对话中按关键词补充最多三条相关记录")),
    "care": (("Important events", "重要事件关心"),
             ("May ask once about an important recent event you mentioned", "允许就近期明确的重要事件自然关心一次")),
    "photos": (("Image understanding", "图片理解"),
               ("Sends photos you send to the model; needs vision = true in config.toml",
                "仅将主动发送的照片交给模型，需在 config.toml 中设置 vision = true")),
    "reactions": (("Emoji reactions", "表情回应"),
                  ("Answers short thanks, confirmations, laughter and stickers with an emoji",
                   "简短致谢、确认、笑声和贴纸用表情回应，不打断有任务的消息")),
    "style": (("Light formatting", "轻量排版"),
              ("Bold headings and item names, monospaced reference numbers", "突出标题与事项名，识别常见编号，格式失败自动改发纯文本")),
    "buttons": (("Buttons", "快捷按钮"), ("Without them, use the confirmation commands", "关闭后仍可用确认命令")),
    "life": (("Notes and scheduling", "生活记录和排程"), ("Notes by category and time suggestions", "启用分类随手记和时间建议")),
    "deadlines": (("Early reminders", "提前提醒"), ("The morning brief shows what is due soon", "早报显示即将到期的事项")),
    "voice": (("Voice transcription", "语音转写"), ("Needs ASR_API_KEY; up to one minute", "需配置 ASR_API_KEY，限一分钟")),
}
DEFAULTS = {"assistant." + k: True for k in FEATURES}
SETTINGS.update({"assistant." + k: (name, "bool", text) for k, (name, text) in FEATURES.items()})


def enabled(store, key):
    name = "assistant." + key
    return bool(get(store, name, DEFAULTS[name]))
