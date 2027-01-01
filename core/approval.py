"""One-shot owner controls. Never expose a confirmation tool to the model."""
import json
import secrets
from core.i18n import L


def offer(store, name, args, ttl=900):
    token = secrets.token_hex(8)
    store.execute("INSERT INTO approvals VALUES(?,unixepoch()+?,?)",
                  (token, ttl, json.dumps([name, args], ensure_ascii=False)))
    return token


async def resolve(store, tools, token, accept):
    row = store.one("DELETE FROM approvals WHERE token=? AND expires>=unixepoch() RETURNING payload", (token,))
    if not row:
        return L("Already handled or expired.", "已处理或已过期。")
    if not accept:
        return L("OK, nothing changed.", "好，不做改动。")
    name, args = json.loads(row["payload"])
    if name == "review_track":
        from datetime import timedelta
        from core import timeutil
        t = store.one("SELECT * FROM tracks WHERE id=? AND revision=? AND created_at=? AND status!='closed'",
                      (args["id"], args["revision"], args["created_at"]))
        if not t:
            return L("This item has changed since. Check it with /track first.", "这件事已有变化，请先用 /track 核对。")
        if args["action"] == "close":
            args = {"id":t["id"], "status":"closed", "note":L("User confirmed: stop following up", "用户确认结束跟进")}
        else:
            days = args["action"]
            args = {"id":t["id"], "next_check":str(timeutil.now().date()+timedelta(days=days))}
        name = "update_track"
    if name == "mail_task":
        m = store.one("SELECT summary FROM mails WHERE id=? AND created_at=?", (args["id"], args["at"]))
        if not m:
            return L("This email has expired.", "这封邮件已过期。")
        import re
        clean = re.sub(r"[\[\]<>!|#\x00-\x1f]", " ", m["summary"])
        args = {"text": L("Email • ", "邮件 • ") + " ".join(clean.split())[:240]}
        name = "add_task"
    result = json.loads(await tools.call(name, args))
    if result.get("error"):
        return L("Could not do it: ", "没能执行：") + str(result["error"])[:160]
    if result.get("needs_confirmation"):
        return L("This needs another check. Please do it in the dashboard.", "需要重新核对，请在后台操作。")
    if name in ("track", "update_track"):
        track = result.get("tracking") or result.get("updated") or {}
        if track.get("status") == "closed":
            return L("Follow-up closed. I will not bring it up again.", "已结束跟进，不再提醒这件事。")
        next_day = track.get("next_check") or track.get("deadline")
        return L("Follow-up saved. ", "已记录跟进。") + (L(f"Next check or key date: {next_day[:10]}.", f"复查或重要日期 {next_day[:10]}。") if next_day else L("See /track.", "可在 /track 查看。"))
    return {"add_task": L("Added to your tasks.", "已写入待办。"), "write_diary": L("Added to your diary.", "已写入日记。"),
            "complete_task": L("Checked off.", "已勾选。"), "forget": L("Archived.", "已归档。"),
            "capture": L("Note saved.", "已写入随手记。")}.get(name, L("Done.", "已执行。"))


def track_choices(store, track):
    def button(title, action):
        args = {k:track[k] for k in ("id","revision","created_at")}
        args["action"] = action
        return (f"#{track['id']} {title}", offer(store,"review_track",args,86400))
    return [button(L("check again in 3 days", "3天后再看"),3), button(L("stop following up", "结束跟进"),"close")]
