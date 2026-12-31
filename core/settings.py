"""Runtime settings editable from the admin UI. Stored in kv as "settings.<key>"; config.toml values are
the defaults. Read them at use time (not at startup) so changes apply without a restart.

To add a setting: add an entry to SETTINGS, read it with settings.get(store, key, default) where it is used.
"""
from __future__ import annotations

from typing import Any

from core.store import Store

# key → (label, type, help). type: text | int | bool | cron | list | longtext
SETTINGS: dict[str, tuple[str, str, str]] = {
    "persona": ("人格与语气", "longtext", "助手的性格和说话方式，会放进每次对话的系统提示。留空恢复默认（prompts/persona.md）。"),
    "llm.model": ("模型", "text", "DeepSeek 模型名，如 deepseek-flash、deepseek-v4-pro"),
    "llm.daily_token_limit": ("每日 token 上限", "int", "超过后当天只响应快捷命令"),
    "mail.vip_senders": ("VIP 发件人", "list", "地址包含这些字符串的邮件至少算「需处理」，每行一个"),
    "mail.push_action": ("推送「需处理」邮件", "bool", "关闭合并通知后生效，紧急及重要邮件始终及时发"),
    "mail.push_fyi": ("推送「可浏览」邮件", "bool", "关闭合并通知后生效，普通通知仍可在 /mail 查看"),
    "cron.mail.check": ("邮件检查频率", "cron", "cron 表达式（配置时区），默认每 5 分钟"),
    "cron.briefing.evening": ("傍晚邮件小结", "cron", "有新邮件才发，默认 18:00"),
    "cron.briefing.morning": ("早报时间", "cron", "cron 表达式，默认每天 8:00"),
    "cron.memory.daily_summary": ("每日对话摘要时间", "cron", "cron 表达式，默认 23:55"),
    "cron.fitness.morning": ("训练提醒时间", "cron", "cron 表达式，默认每天 9:00（休息日不发）"),
    "fitness.reminder_note": ("训练提醒附言", "text", "训练提醒末尾的一句话，如饮食重点"),
    "chat.enabled": ("主动聊天", "bool", "助手偶尔主动找你聊几句日常"),
    "chat.hours": ("主动聊天时段", "text", "只在这个时段内主动开口，格式 9-22（配置时区，前闭后开）"),
    "chat.daily_target": ("每天大约几次", "float", "期望值，实际随机；你没回复时会自动减少"),
    "chat.min_gap_hours": ("两次主动聊天最少间隔（小时）", "int", "避免扎堆"),
    "cron.memory.maintenance": ("记忆清理时间", "cron", "每晚归档过期记忆、清掉旧数据，不调用大模型"),
    "cron.memory.review": ("记忆整理时间", "cron", "每周一次：合并重复、归档过时记忆（调用一次大模型）"),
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

FEATURES = {
    "quiet": ("合并通知", "训练和记忆整理并入早报，普通邮件早晚汇总，重要邮件即时摘要"),
    "focus": ("精简早报", "突出截止、计划和跟进，/brief 仍可查详情"),
    "recall": ("关联记忆", "仅在对话中按关键词补充最多三条相关记录"),
    "care": ("重要事件关心", "允许就近期明确的重要事件自然关心一次"),
    "photos": ("图片理解", "仅将主动发送的照片交给 DeepSeek Flash"),
    "reactions": ("表情回应", "简短致谢、确认、笑声和贴纸用表情回应，不打断有任务的消息"),
    "style": ("轻量排版", "突出标题与事项名，识别常见编号，格式失败自动改发纯文本"),
    "shortcuts": ("文字链接", "每条最多两个配置文件中预设的入口，不展开网页预览"),
    "buttons": ("快捷按钮", "关闭后仍可用确认命令"),
    "life": ("生活记录和排程", "启用分类随手记和时间建议"),
    "deadlines": ("提前提醒", "早报显示即将到期的事项"),
    "games": ("游戏资讯搜索", "仅 /game 主动查询，使用现有模型额度"),
    "links": ("公开链接摘要", "仅 /clip 读取公开网页，不发送历史记录"),
    "voice": ("语音转写", "还需配置专用转写密钥，限一分钟"),
}
DEFAULTS = {"assistant." + k: k != "voice" for k in FEATURES}
SETTINGS.update({"assistant." + k: (v[0], "bool", v[1]) for k, v in FEATURES.items()})


def enabled(store, key):
    name = "assistant." + key
    return bool(get(store, name, DEFAULTS[name]))
