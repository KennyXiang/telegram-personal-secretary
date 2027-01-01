"""Minimal cron scheduler. Jobs run in the owner's zone; failures are tracked and alerted."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from croniter import croniter

from core import timeutil
from core.store import Store
from core.types import URGENT, Job
from core.i18n import L

log = logging.getLogger(__name__)
ALERT_AFTER = 3            # consecutive failures before alerting the owner
ALERT_SILENCE = timedelta(hours=6)


class Scheduler:
    def __init__(self, store: Store, notify: Callable[[str, str], Awaitable[None]]):
        self.store = store
        self.notify = notify
        self.jobs: dict[str, Job] = {}
        self._next: dict[str, datetime] = {}
        self._running: set[asyncio.Task] = set()

    def add(self, job: Job) -> None:
        if job.name in self.jobs:
            raise ValueError(L(f"duplicate job name: {job.name}", f"任务名重复: {job.name}"))
        croniter(job.cron)  # validate early
        self.jobs[job.name] = job
        self._next[job.name] = croniter(job.cron, timeutil.now()).get_next(datetime)

    def set_cron(self, name: str, cron: str) -> None:
        """Change a job's schedule at runtime (admin UI)."""
        if name not in self.jobs:
            raise KeyError(name)
        if not croniter.is_valid(cron):
            raise ValueError(L(f"invalid cron expression: {cron}", f"cron 表达式无效: {cron}"))
        job = self.jobs[name]
        self.jobs[name] = Job(job.name, cron, job.func)
        self._next[name] = croniter(cron, timeutil.now()).get_next(datetime)

    async def run_forever(self) -> None:
        while True:
            now = timeutil.now()
            for name, at in list(self._next.items()):
                if at <= now:
                    self._next[name] = croniter(self.jobs[name].cron, now).get_next(datetime)
                    t = asyncio.create_task(self.run_job(name))
                    self._running.add(t)
                    t.add_done_callback(self._running.discard)
            wake = min(self._next.values(), default=now + timedelta(seconds=30))
            await asyncio.sleep(max(1.0, min(30.0, (wake - timeutil.now()).total_seconds())))

    async def run_job(self, name: str) -> None:
        job = self.jobs[name]
        try:
            await job.func()
            self.store.execute(
                "INSERT INTO jobs_state(name,last_run,last_ok,last_error,fail_streak) VALUES(?,?,1,NULL,0) "
                "ON CONFLICT(name) DO UPDATE SET last_run=excluded.last_run,last_ok=1,last_error=NULL,fail_streak=0",
                (name, timeutil.to_db(timeutil.now())))
        except Exception as e:  # noqa: BLE001 — one job failing must not stop the scheduler
            log.exception("job %s failed", name)
            await self._record_failure(name, f"{type(e).__name__}: {e}")

    async def _record_failure(self, name: str, err: str) -> None:
        now = timeutil.now()
        self.store.execute(
            "INSERT INTO jobs_state(name,last_run,last_ok,last_error,fail_streak) VALUES(?,?,0,?,1) "
            "ON CONFLICT(name) DO UPDATE SET last_run=excluded.last_run,last_ok=0,"
            "last_error=excluded.last_error,fail_streak=fail_streak+1",
            (name, timeutil.to_db(now), err[:500]))
        st = self.store.one("SELECT fail_streak, alerted_at FROM jobs_state WHERE name=?", (name,))
        recently = st["alerted_at"] and now - timeutil.from_db(st["alerted_at"]) < ALERT_SILENCE
        if st["fail_streak"] >= ALERT_AFTER and not recently:
            self.store.execute("UPDATE jobs_state SET alerted_at=? WHERE name=?", (timeutil.to_db(now), name))
            await self.notify(L(f"⚠️ Scheduled job \"{name}\" has failed {st['fail_streak']} times in a row: {err[:200]}", f"⚠️ 定时任务「{name}」已连续失败 {st['fail_streak']} 次：{err[:200]}"), URGENT)
