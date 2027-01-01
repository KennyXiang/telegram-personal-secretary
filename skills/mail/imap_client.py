"""Read-only IMAP access. Uses EXAMINE (readonly select) + BODY.PEEK, so nothing on the server
changes — not even the \\Seen flag. Blocking; call through asyncio.to_thread."""
from __future__ import annotations

import html
import imaplib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from core.i18n import L

FETCH_BYTES = 60_000      # only the first 60 KB of each message (headers + text, no attachments)
FIRST_RUN_HOURS = 24      # on the first run only look at the last day
MAX_PER_RUN = 30
SNIPPET_CHARS = 3000
TIMEOUT = 30


@dataclass
class Account:
    name: str
    host: str
    user: str
    password: str
    port: int = 993
    folder: str = "INBOX"


@dataclass
class RawMail:
    uid: int
    from_name: str
    from_addr: str
    subject: str
    sent_at: datetime | None
    snippet: str
    bulk: bool                # has List-Unsubscribe / Precedence: bulk|list → newsletter / marketing
    message_id: str = ""


def _text_of(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, ValueError, AssertionError):  # truncated or odd charset
        payload = part.get_payload(decode=True) or b""
        text = payload.decode(part.get_content_charset() or "utf-8", "replace")
    if part.get_content_subtype() == "html":
        text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\s+", " ", text).strip()


def parse(uid: int, raw: bytes) -> RawMail:
    msg = message_from_bytes(raw, policy=policy.default)
    name, addr = (getaddresses([str(msg.get("From", ""))]) or [("", "")])[0]
    try:
        sent = parsedate_to_datetime(str(msg["Date"])) if msg["Date"] else None
    except (TypeError, ValueError):
        sent = None
    prec = str(msg.get("Precedence", "")).lower()
    return RawMail(
        uid=uid, from_name=name, from_addr=addr.lower(),
        subject=str(msg.get("Subject", "")).strip()[:300],
        sent_at=sent, snippet=_text_of(msg)[:SNIPPET_CHARS],
        message_id=str(msg.get("Message-ID","")).strip()[:300],
        bulk=bool(msg.get("List-Unsubscribe")) or prec in ("bulk", "list", "junk"))


def fetch_new(acct: Account, last_uidvalidity: int | None, last_uid: int | None) -> tuple[int, list[RawMail]]:
    """Return (uidvalidity, new mails with uid > last_uid). Resets if UIDVALIDITY changed."""
    imap = imaplib.IMAP4_SSL(acct.host, acct.port, timeout=TIMEOUT)
    try:
        imap.login(acct.user, acct.password)
        typ, _ = imap.select(acct.folder, readonly=True)
        if typ != "OK":
            raise RuntimeError(L(f"cannot open {acct.folder}", f"无法打开 {acct.folder}"))
        uidvalidity = int(imap.response("UIDVALIDITY")[1][0])
        if last_uidvalidity != uidvalidity or not last_uid:
            since = (datetime.now() - timedelta(hours=FIRST_RUN_HOURS)).strftime("%d-%b-%Y")
            typ, data = imap.uid("SEARCH", None, "SINCE", since)
            last_uid = 0
        else:
            typ, data = imap.uid("SEARCH", None, "UID", f"{last_uid + 1}:*")
        if typ != "OK":
            raise RuntimeError(L("mail search failed, cursor kept", "邮件检索失败，保留游标"))
        uids = sorted(u for u in map(int, (data[0] or b"").split()) if u > last_uid)[:MAX_PER_RUN]
        mails = []
        for uid in uids:
            typ, data = imap.uid("FETCH", str(uid), f"(BODY.PEEK[]<0.{FETCH_BYTES}>)")
            raw = next((d[1] for d in data or () if isinstance(d, tuple)), None)
            if typ == "OK" and raw:
                mails.append(parse(uid, raw))
            elif mails:
                break
            else:
                raise RuntimeError(L("mail fetch failed, cursor kept", "邮件读取失败，保留游标"))
        return uidvalidity, mails
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001
            pass
