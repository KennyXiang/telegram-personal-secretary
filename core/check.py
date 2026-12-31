"""Check the setup without starting the assistant: python -m core.check

Tries each configured service once and says what to fix. Never prints keys, passwords or mail content.
Exit code 0 = everything configured works; 1 = something needs fixing.
"""
from __future__ import annotations

import asyncio
import imaplib
import os
import re
import sys
import tomllib
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from core import timeutil
from core.app import ROOT, load_config, load_env
from core.brain import PERSONA_FILE
from core.llm import DEFAULT_BASE_URL, LLM, LLMError
from core.store import Store
from skills.obsidian.skill import vault_dir

OK, SKIP, BAD = "✅", "➖", "❌"
Result = tuple[str, str, str]  # mark, name, detail
PING = {"type": "function", "function": {
    "name": "ping", "description": "Connection test", "parameters": {"type": "object", "properties": {}}}}


async def check_llm(cfg: dict) -> Result:
    c = cfg.get("llm", {})
    key = os.environ.get("LLM_API_KEY", "")
    if not key:
        return BAD, "大模型", "在 .env 填写 LLM_API_KEY（本地模型不需要密钥时填任意字符）"
    if not c.get("model"):
        return BAD, "大模型", "在 config.toml 的 [llm] 填写 model"
    store = Store(":memory:")
    llm = LLM(store, key, c.get("base_url") or DEFAULT_BASE_URL, c["model"], extra_body=c.get("extra_body"))
    try:
        out = await llm.chat([{"role": "user", "content": "Call the ping tool now."}], tools=[PING])
    except LLMError as e:
        hint = {"HTTP 401": "密钥无效", "HTTP 403": "密钥没有权限", "HTTP 404": "检查 base_url 和模型名",
                "HTTP 429": "额度不足或请求过多"}.get(str(e), "检查 base_url、模型名和网络")
        return BAD, "大模型", f"{str(e)[:80]}：{hint}"
    finally:
        await llm.close()
        store.close()
    if not out.get("tool_calls"):
        return BAD, "大模型", f"{c['model']} 能回复，但没有调用工具，待办和提醒会不可用；换一个支持工具调用的模型"
    return OK, "大模型", f"{c['model']}，支持工具调用"


async def check_telegram() -> Result:
    token, owner = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_OWNER_ID", "").strip()
    if not token:
        return BAD, "Telegram", "在 .env 填写 TELEGRAM_BOT_TOKEN（找 @BotFather 创建机器人）"
    try:
        async with httpx.AsyncClient(timeout=20) as http:
            data = (await http.get(f"https://api.telegram.org/bot{token}/getMe")).json()
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:  # the message may hold the token: show the type only
        return BAD, "Telegram", f"连接失败（{type(e).__name__}），检查网络或代理"
    if not data.get("ok"):
        return BAD, "Telegram", "令牌无效，检查 TELEGRAM_BOT_TOKEN"
    name = "@" + str(data["result"].get("username"))
    if not owner:
        return BAD, "Telegram", f"{name} 可用，还缺 TELEGRAM_OWNER_ID：启动后私聊机器人会得到你的 ID"
    if not owner.isdigit():
        return BAD, "Telegram", "TELEGRAM_OWNER_ID 必须是数字 ID，不是用户名"
    return OK, "Telegram", name


def check_mailbox(a: dict) -> Result:
    name = f"邮箱 {a.get('name', '?')}"
    missing = [k for k in ("name", "host", "user_env", "pass_env") if not a.get(k)]
    if missing:
        return BAD, name, f"config.toml 中这一行缺少 {', '.join(missing)}"
    user, pw = os.environ.get(a["user_env"], "").strip(), os.environ.get(a["pass_env"], "").replace(" ", "")
    if not user and not pw:
        return SKIP, name, "未配置"
    if not user or not pw:
        return BAD, name, f".env 中还缺 {a['pass_env'] if user else a['user_env']}"
    try:
        imap = imaplib.IMAP4_SSL(a["host"], int(a.get("port", 993)), timeout=20)
    except OSError as e:
        return BAD, name, f"连不上 {a['host']}（{type(e).__name__}）"
    try:
        imap.login(user, pw)
        if imap.select(a.get("folder", "INBOX"), readonly=True)[0] != "OK":
            return BAD, name, "登录成功，但打不开收件箱"
        return OK, name, "登录成功"
    except (imaplib.IMAP4.error, OSError):
        return BAD, name, "登录失败：确认已开启 IMAP，并使用应用专用密码或授权码，不是登录密码"
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001
            pass


def check_folder(name: str, path: Path) -> Result:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".secretary-check"
        probe.write_text("")
        probe.unlink()
    except OSError as e:
        return BAD, name, f"{path} 不可写（{type(e).__name__}）"
    return OK, name, str(path)


async def run_checks(cfg: dict) -> list[Result]:
    out: list[Result] = []
    tz = cfg.get("app", {}).get("tz", "UTC")
    try:
        ZoneInfo(tz)
        timeutil.set_tz(tz)
        out.append((OK, "时区", tz))
    except (KeyError, ValueError, OSError):
        out.append((BAD, "时区", f"{tz} 无效，使用 Asia/Shanghai 这样的名称"))
    out += [await check_llm(cfg), await check_telegram()]
    skills = cfg.get("skills", {})
    if "mail" in skills.get("enabled", []):
        for a in skills.get("mail", {}).get("accounts", []):
            out.append(await asyncio.to_thread(check_mailbox, a))
    out.append((OK, "语音转写", "已填密钥，未实际调用") if os.environ.get("ASR_API_KEY") else (SKIP, "语音转写", "未配置"))
    data = Path(os.environ.get("SECRETARY_DATA_DIR", cfg.get("app", {}).get("data_dir", ROOT / "data")))
    out += [check_folder("数据目录", data), check_folder("笔记目录", vault_dir())]
    persona = PERSONA_FILE.read_text(encoding="utf-8").strip() if PERSONA_FILE.exists() else ""
    out.append((OK, "角色卡", f"{len(persona)} 字") if persona else (SKIP, "角色卡", "prompts/persona.md 为空"))
    return out


def main() -> int:
    load_env(ROOT / ".env")
    if not (ROOT / ".env").exists() and not os.environ.get("LLM_API_KEY"):
        print(f"{SKIP} 没有 .env，只检查环境变量。可运行 cp .env.example .env")
    if not os.environ.get("SECRETARY_CONFIG") and not (ROOT / "config.toml").exists():
        print(f"{BAD} 没有 config.toml。运行 cp config.example.toml config.toml 后再检查")
        return 1
    try:
        cfg = load_config()
    except tomllib.TOMLDecodeError as e:
        print(f"{BAD} config.toml 格式错误：{re.sub(r'[\r\n]+', ' ', str(e))}")
        return 1
    results = asyncio.run(run_checks(cfg))
    for mark, name, detail in results:
        print(f"{mark} {name}：{detail}")
    bad = sum(r[0] == BAD for r in results)
    print(f"\n还有 {bad} 项需要处理。" if bad else "\n配置可用。")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
