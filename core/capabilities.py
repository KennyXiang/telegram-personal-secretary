"""A bundled handbook filtered by live configuration, without remote checks."""
import os
from pathlib import Path

from core import settings, timeutil

FILE = Path(__file__).resolve().parents[1] / "prompts" / "capabilities.md"
SECTIONS = {s.split("\n",1)[0]:s.split("\n",1)[1].strip() for s in
            FILE.read_text(encoding="utf-8").split("\n## ")[1:]}
RELEASES = SECTIONS["更新记录"].removeprefix("### ").split("\n### ")
VERSION = RELEASES[0].split(" · ")[0]
GUIDES = [line[2:].split(" | ") for line in SECTIONS["当前能力"].splitlines() if line.startswith("- ")]
NOTES = dict(line[2:].split(" | ",1) for line in SECTIONS["使用条件"].splitlines() if line.startswith("- "))
REQUIRES = {"quiet":"briefing", "focus":"briefing", "recall":"memory", "care":"chat",
            "photos":"telegram", "reactions":"telegram", "style":"telegram", "shortcuts":"telegram",
            "buttons":"telegram", "life":"life", "deadlines":"briefing", "games":"life",
            "links":"life", "voice":"telegram"}


class Handbook:
    def __init__(self, app):
        self.app = app

    def describe(self, compact=False):
        a = self.app
        s = a.store
        active = {x.name for x in a.skills} | {x.name for x in a.channels}
        mail = next((x for x in a.skills if x.name == "mail"), None)
        chat = next((x for x in a.skills if x.name == "chat"), None)
        now = timeutil.now()
        available, disabled = [], []
        for key, label, detail in GUIDES:
            if key not in active:
                disabled.append(label + "未加载")
                continue
            if key == "mail":
                label += f"（已配置 {len(mail.accounts)} 个邮箱）"
                if not mail.accounts:
                    disabled.append("新邮件巡检未配置")
                    continue
            if key == "life" and not settings.enabled(s,"life"):
                detail = "仅可用 /notes 查已存分类记录，写入和排程已关闭。"
            if key == "chat":
                paused = s.kv_get("chat.paused_until")
                if not settings.get(s,"chat.enabled",chat.setting_defaults()["chat.enabled"]):
                    disabled.append("主动聊天已关闭")
                    continue
                if paused and timeutil.from_db(paused)>now:
                    disabled.append("主动聊天暂停中")
                    continue
            available.append(label if compact else "• " + label + "：" + detail)
        model = a.llm.model
        ready = a.llm.configured and a.llm.used_today() < a.llm.daily_token_limit
        if not ready:
            disabled.append("模型未配置或今日额度用尽，仍可使用本地命令")
        web = s.kv_get("life.web", {})
        quota = web.get("n",0) if web.get("day")==str(now.date()) else 0
        off = {r["key"].removeprefix("settings.assistant.") for r in s.all(
            "SELECT key FROM kv WHERE key GLOB 'settings.assistant.*' AND value='false'")}
        on, tips = [], []
        for key,(label,_) in settings.FEATURES.items():
            if REQUIRES[key] not in active:
                continue
            reason = ""
            if key in off or (not settings.DEFAULTS["assistant."+key] and not settings.enabled(s,key)):
                reason = "已关闭"
            elif key == "voice" and not os.getenv("SECRETARY_ASR_KEY"):
                reason = "缺少服务配置"
            elif key in ("links","games","photos") and (not ready or model!="deepseek-flash"):
                reason = "当前模型不可用"
            elif key in ("games","links") and quota>=6:
                reason = "今日次数用尽"
            if reason:
                disabled.append(label+reason)
            else:
                on.append(label)
                if key in NOTES:
                    tips.append(NOTES[key])
        if compact:
            return (f"当前手册 {VERSION}（以此为准，开关不保证远端在线）。已加载："+"、".join(available)
                    +"。已开："+"、".join(on)+"。不可用："+"、".join(disabled or ["无"])
                    +"。近期变化："+"、".join(v.split("\n",1)[0].split(" · ")[-1] for v in RELEASES[:3])
                    +"。可查 /abilities、/updates。")
        blocks = [f"助手 · {VERSION} · {model}\n以下按当前配置列出，外部服务以实际响应为准。", *available,
                  "已开启\n"+"、".join(on or ["无"]), *tips]
        if disabled:
            blocks.append("暂不可用\n"+"；".join(disabled))
        blocks += [SECTIONS["边界"], "更多命令 /help · 版本变化 /updates"]
        return "\n\n".join(blocks)

    def context(self):
        return self.describe(compact=True)

    async def abilities(self, args):
        """/abilities — 查看当前能力、使用条件和未启用功能"""
        return self.describe()

    async def updates(self, args):
        """/updates — 近期版本变化，/updates D19 查指定版本"""
        versions = [v for v in RELEASES if v.startswith(args.upper()+" · ")] if args else RELEASES[:6]
        if not versions:
            return "手册里没有这个版本。发 /updates 看最近更新。"
        return "历史变化 · 当前开关见 /abilities\n\n" + "\n\n".join(v.strip() for v in versions)
