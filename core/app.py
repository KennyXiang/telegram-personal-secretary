"""Entry point: python -m core.app. Wires config → store → channels → skills → scheduler."""
from __future__ import annotations

import asyncio
import importlib
import logging
import os
import signal
import time
import tomllib
from pathlib import Path

from core import settings, timeutil
from core.admin import Admin
from core.brain import Brain
from core.capabilities import Handbook
from core.context import Context
from core.events import Events
from core.llm import LLM
from core.notify import Notifier
from core.scheduler import Scheduler
from core.store import Store
from core.tools import ToolRegistry
from core.types import ALL_PERMS, INFO, Channel, Command, Job, Message, Skill

log = logging.getLogger("secretary")
ROOT = Path(__file__).resolve().parent.parent
BACKUPS_KEPT = 7


def load_env(path: Path) -> None:
    """Tiny .env loader (KEY=VALUE lines); real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_config() -> dict:
    path = Path(os.environ.get("SECRETARY_CONFIG", ROOT / "config.toml"))
    if not path.exists():
        path = ROOT / "config.example.toml"
    with open(path, "rb") as f:
        return tomllib.load(f)


def rss_mib() -> float:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    if os.name == "nt":
        import ctypes
        counters = (ctypes.c_size_t * 12)()
        if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),
                                                    ctypes.byref(counters), ctypes.sizeof(counters)):
            return counters[1 + 8 // ctypes.sizeof(ctypes.c_size_t)] / 1048576
        return 0.0
    import resource  # macOS fallback: peak RSS in bytes
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 / 1024


class App:
    def __init__(self, cfg: dict, dry_run: bool = False):
        self.cfg = cfg
        self.dry_run = dry_run
        self.started = time.time()
        app_cfg = cfg.get("app", {})
        timeutil.set_tz(app_cfg.get("tz", "UTC"))
        self.data_dir = Path(os.environ.get("SECRETARY_DATA_DIR", app_cfg.get("data_dir", ROOT / "data")))
        self.store = Store(self.data_dir / "secretary.db")
        llm_cfg = cfg.get("llm", {})
        self.llm = LLM(self.store, os.environ.get("DEEPSEEK_API_KEY", ""),
                       base_url=llm_cfg.get("base_url", "https://api.deepseek.com"),
                       model=llm_cfg.get("model", "deepseek-flash"),
                       daily_token_limit=int(llm_cfg.get("daily_token_limit", 1_000_000)))
        n = cfg.get("notify", {})
        self.notify = Notifier("console" if dry_run else n.get("primary", "telegram"),
                               [] if dry_run else n.get("urgent", []))
        self.notify.store = self.store
        self.tools = ToolRegistry(self.store)
        self.events = Events()
        self.scheduler = Scheduler(self.store, self.notify)
        self.commands: dict[str, tuple[str, Command]] = {}
        self.skills: list[Skill] = []
        self.channels: list[Channel] = []
        self._lock = asyncio.Lock()
        self.brain: Brain | None = None
        self.cron_defaults: dict[str, str] = {}
        self.admin: Admin | None = None

    # --- wiring --------------------------------------------------------------
    def _load_channels(self) -> None:
        names = ["console"] if self.dry_run else self.cfg.get("channels", {}).get("enabled", ["telegram"])
        for name in names:
            mod = importlib.import_module(f"channels.{name}")
            ch = mod.create(self.cfg.get("channels", {}).get(name, {}), self.store)
            if ch is None:
                log.warning("channel %s not configured, skipped", name)
                continue
            self.channels.append(ch)
            self.notify.add(ch)
        if not self.channels:
            raise SystemExit("没有可用的消息渠道，请检查 .env / config.toml")

    async def _load_skills(self) -> None:
        skills_cfg = self.cfg.get("skills", {})
        names = list(skills_cfg.get("enabled", []))
        self.notify.batch = "briefing" in names
        for name in names:
            skill: Skill = importlib.import_module(f"skills.{name}.skill").create()
            unknown = skill.permissions - ALL_PERMS
            if unknown:
                raise SystemExit(f"skill {name} 声明了未知权限 {unknown}")
            await skill.setup(Context(self.store, self.notify, self.llm, skills_cfg.get(name, {}), self.events,
                                      lambda: self.brain.system_prompt() if self.brain else ""))
            for t in skill.tools():
                self.tools.register(skill, t)
            for j in skill.jobs():
                self.scheduler.add(j)
            for cmd, h in skill.commands().items():
                self.commands[cmd] = (name, h)
            self.skills.append(skill)
            log.info("skill %s loaded", name)

    def _core_jobs_and_commands(self) -> None:
        self.scheduler.add(Job("core.backup", "0 4 * * *", self.backup))
        self.handbook = Handbook(self)
        self.commands["abilities"] = ("core", self.handbook.abilities)
        self.commands["updates"] = ("core", self.handbook.updates)
        self.commands["help"] = ("core", self.cmd_help)
        self.commands["command"] = ("core", self.cmd_help)
        self.commands["status"] = ("core", self.cmd_status)

    # --- core features -------------------------------------------------------
    async def backup(self) -> None:
        """Nightly: snapshot the DB, keep 7; prune chat history (>30 days) and audit log (>60 days)."""
        self.store.execute("DELETE FROM messages WHERE created_at < datetime('now', '-30 days')")
        self.store.execute("DELETE FROM audit WHERE ts < datetime('now', '-60 days')")
        self.store.execute("DELETE FROM approvals WHERE expires < unixepoch()")
        self.store.execute("DELETE FROM decisions WHERE id <= (SELECT max(id)-300 FROM decisions)")
        d = self.data_dir / "backups"
        self.store.backup(d / f"secretary-{timeutil.now():%Y%m%d}.db")
        for old in sorted(d.glob("secretary-*.db"))[:-BACKUPS_KEPT]:
            old.unlink()

    def link_context(self) -> str:
        links = self.cfg.get("channels", {}).get("telegram", {}).get("links", {})
        if not links or not settings.enabled(self.store, "shortcuts"):
            return ""
        return "## 可用入口\n需要用户去这些页面操作时，原样写出入口名，客户端会加链接：" + "、".join(links)

    async def cmd_help(self, _: str) -> str:
        """/command（或 /help）— 显示所有命令和用法"""
        lines = ["直接用自然语言跟我说就行，比如「明天下午三点提醒我开会」「记住我习惯早起」「帮我跟进退款」。",
                 "", "快捷命令（不经过大模型，不花 token）："]
        seen = set()
        for _c, (_s, h) in sorted(self.commands.items()):
            if h in seen:
                continue
            seen.add(h)
            lines.append("• " + ((h.__doc__ or "").strip() or f"/{_c}"))
        if any(c.name == "telegram" for c in self.channels):
            lines.append("• 回复一张贴纸发 /sticker，让我发出这张贴纸。")
        return "\n".join(lines)

    async def cmd_status(self, _: str) -> str:
        """/status — 运行状态：内存、今日 token、各定时任务上次运行结果"""
        up = int(time.time() - self.started)
        jobs = self.store.all("SELECT name,last_run,last_ok,last_error FROM jobs_state ORDER BY name")
        lines = [f"运行 {up // 86400}天{up % 86400 // 3600}小时{up % 3600 // 60}分",
                 f"内存 {rss_mib():.1f} MiB",
                 f"今日 token {self.llm.used_today()} / {self.llm.daily_token_limit}（模型 {self.llm.model}）",
                 f"技能 {', '.join(s.name for s in self.skills)}",
                 f"渠道 {', '.join(c.name for c in self.channels)}"]
        for j in jobs:
            if j["name"] not in self.scheduler.jobs:  # leftover from a removed skill
                continue
            mark = "✅" if j["last_ok"] else f"❌ {(j['last_error'] or '')[:80]}"
            lines.append(f"• {j['name']} {timeutil.fmt(j['last_run'])} {mark}")
        return "\n".join(lines)

    async def on_message(self, msg: Message) -> None:
        async with self._lock:  # one conversation turn at a time keeps history ordered
            reply = await self.brain.handle(msg)
            await self.notify(reply, INFO, buttons=self.brain.pending)

    # --- lifecycle -----------------------------------------------------------
    async def setup(self) -> None:
        self._load_channels()
        await self._load_skills()
        self._core_jobs_and_commands()
        self.cron_defaults = {n: j.cron for n, j in self.scheduler.jobs.items()}
        for name in self.scheduler.jobs:  # schedules changed in the admin UI
            if cron := settings.get(self.store, f"cron.{name}"):
                try:
                    self.scheduler.set_cron(name, cron)
                except ValueError:
                    log.warning("ignoring invalid saved cron for %s: %s", name, cron)
        adm = self.cfg.get("admin", {})
        if adm.get("enabled", False):
            self.admin = Admin(self, "127.0.0.1" if self.dry_run else adm.get("host", "127.0.0.1"),
                               int(adm.get("port", 5050)))
            try:
                self.admin.start()
            except OSError as e:  # the admin page must never take the bot down
                log.error("admin UI disabled: cannot bind port %s: %s", self.admin.port, e)
                self.admin = None
        self.brain = Brain(self.store, self.llm, self.tools, {k: h for k, (_s, h) in self.commands.items()},
                           [s.context for s in self.skills] + [self.link_context, self.handbook.context])
        log.info("secretary started: skills=%s channels=%s", [s.name for s in self.skills],
                 [c.name for c in self.channels])

    async def run(self) -> None:
        await self.setup()
        tasks = [asyncio.create_task(self.scheduler.run_forever(), name="scheduler")]
        tasks += [asyncio.create_task(c.start(self.on_message), name=f"channel:{c.name}")
                  for c in self.channels if c.bidirectional]
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        waiter = asyncio.create_task(stop.wait())
        done, _ = await asyncio.wait(tasks + [waiter], return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            if t is not waiter and t.exception():
                log.error("task %s crashed", t.get_name(), exc_info=t.exception())
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.admin:
            self.admin.stop()
        for c in self.channels:
            await c.close()
        await self.llm.close()
        self.store.close()
        log.info("secretary stopped")


def main() -> None:
    load_env(ROOT / ".env")
    logging.basicConfig(level=os.environ.get("SECRETARY_LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines include the bot token URL
    dry = os.environ.get("SECRETARY_DRY_RUN") == "1"
    asyncio.run(App(load_config(), dry_run=dry).run())


if __name__ == "__main__":
    main()
