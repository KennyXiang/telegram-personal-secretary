"""A bundled handbook filtered by live configuration, without remote checks."""
from pathlib import Path

from core import settings, timeutil
from core.i18n import LANGUAGES, L, language

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"


class Book:
    """prompts/<language>/capabilities.md. Sections are read by position: abilities, conditions, limits, releases."""
    def __init__(self, lang: str):
        parts = (PROMPTS / lang / "capabilities.md").read_text(encoding="utf-8").split("\n## ")[1:]
        abilities, conditions, self.limits, releases = (p.split("\n", 1)[1].strip() for p in parts)
        self.releases = releases.removeprefix("### ").split("\n### ")
        self.version = self.releases[0].split(" · ")[0]
        self.guides = [line[2:].split(" | ") for line in abilities.splitlines() if line.startswith("- ")]
        self.notes = dict(line[2:].split(" | ", 1) for line in conditions.splitlines() if line.startswith("- "))


BOOKS = {lang: Book(lang) for lang in LANGUAGES}


REQUIRES = {"quiet":"briefing", "focus":"briefing", "recall":"memory", "care":"chat",
            "photos":"telegram", "reactions":"telegram", "style":"telegram",
            "buttons":"telegram", "life":"life", "deadlines":"briefing", "voice":"telegram"}


class Handbook:
    def __init__(self, app):
        self.app = app

    def describe(self, compact=False):
        a, book = self.app, BOOKS[language()]
        s = a.store
        comma = L(", ", "、")
        active = {x.name for x in a.skills} | {x.name for x in a.channels}
        mail = next((x for x in a.skills if x.name == "mail"), None)
        chat = next((x for x in a.skills if x.name == "chat"), None)
        now = timeutil.now()
        available, disabled = [], []
        for key, label, detail in book.guides:
            if key not in active:
                disabled.append(label + L(" not loaded", "未加载"))
                continue
            if key == "mail":
                label += L(f" ({len(mail.accounts)} mailbox(es) configured)", f"（已配置 {len(mail.accounts)} 个邮箱）")
                if not mail.accounts:
                    disabled.append(L("email checks not configured", "新邮件巡检未配置"))
                    continue
            if key == "life" and not settings.enabled(s,"life"):
                detail = L("Only /notes is available; saving and scheduling are off.", "仅可用 /notes 查已存分类记录，写入和排程已关闭。")
            if key == "chat":
                paused = s.kv_get("chat.paused_until")
                if not settings.get(s,"chat.enabled",chat.setting_defaults()["chat.enabled"]):
                    disabled.append(L("proactive chat off", "主动聊天已关闭"))
                    continue
                if paused and timeutil.from_db(paused)>now:
                    disabled.append(L("proactive chat paused", "主动聊天暂停中"))
                    continue
            available.append(label if compact else "• " + label + L(": ", "：") + detail)
        model = a.llm.model or L("model not set", "模型未配置")
        ready = a.llm.configured and a.llm.used_today() < a.llm.daily_token_limit
        if not ready:
            disabled.append(L("model not configured or daily limit reached; commands still work", "模型未配置或今日额度用尽，仍可使用本地命令"))
        off = {r["key"].removeprefix("settings.assistant.") for r in s.all(
            "SELECT key FROM kv WHERE key GLOB 'settings.assistant.*' AND value='false'")}
        on, tips = [], []
        for key in settings.FEATURES:
            label = settings.label("assistant." + key)
            if REQUIRES[key] not in active:
                continue
            reason = ""
            if key in off or (not settings.DEFAULTS["assistant."+key] and not settings.enabled(s,key)):
                reason = L(" is off", "已关闭")
            elif key == "voice" and not a.llm.voice_ready:
                reason = L(" is missing its service configuration", "缺少服务配置")
            elif key == "photos" and (not ready or not a.llm.vision):
                reason = L(" is not available with the current model", "当前模型不可用")
            if reason:
                disabled.append(label+reason)
            else:
                on.append(label)
                if key in book.notes:
                    tips.append(book.notes[key])
        if compact:
            return (L(f"Handbook {book.version} (authoritative; switches do not prove that remote services are up). Loaded: ", f"当前手册 {book.version}（以此为准，开关不保证远端在线）。已加载：")+comma.join(available)
                    +L(". On: ", "。已开：")+comma.join(on)+L(". Unavailable: ", "。不可用：")+comma.join(disabled or [L("none", "无")])
                    +L(". Recent changes: ", "。近期变化：")+comma.join(v.split("\n",1)[0].split(" · ")[-1] for v in book.releases[:3])
                    +L(". See /abilities and /updates.", "。可查 /abilities、/updates。"))
        blocks = [L(f"Assistant · {book.version} · {model}\nBased on the current configuration. External services may still fail.", f"助手 · {book.version} · {model}\n以下按当前配置列出，外部服务以实际响应为准。"), *available,
                  L("On\n", "已开启\n")+comma.join(on or [L("none", "无")]), *tips]
        if disabled:
            blocks.append(L("Unavailable\n", "暂不可用\n")+"; ".join(disabled))
        blocks += [book.limits, L("More commands: /help · Version history: /updates", "更多命令 /help · 版本变化 /updates")]
        return "\n\n".join(blocks)

    def context(self):
        return self.describe(compact=True)

    async def abilities(self, args):
        """/abilities — what I can do now, conditions and what is off
        /abilities — 查看当前能力、使用条件和未启用功能"""
        return self.describe()

    async def updates(self, args):
        """/updates — recent changes; /updates D19 for one version
        /updates — 近期版本变化，/updates D19 查指定版本"""
        releases = BOOKS[language()].releases
        versions = [v for v in releases if v.startswith(args.upper()+" · ")] if args else releases[:6]
        if not versions:
            return L("No such version in the handbook. Send /updates for recent changes.", "手册里没有这个版本。发 /updates 看最近更新。")
        return L("Version history · current switches: /abilities\n\n", "历史变化 · 当前开关见 /abilities\n\n") + "\n\n".join(v.strip() for v in versions)
