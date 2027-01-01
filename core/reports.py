"""One blank line between report items, one newline inside an item."""
import re
from collections.abc import Iterable

HEADINGS = {"⚠️ 已逾期", "📌 今天", "⏰ 今天的提醒", "🔎 跟进事项", "📧 邮件（过去 24 小时）",
            "⚠️ Overdue", "📌 Today", "⏰ Reminders today", "🔎 Follow-ups", "📧 Email (last 24 hours)",
            "Evening email summary", "📌 Do first", "✅ Nothing to do", "Do first", "Nothing to do",
            "傍晚邮件小结", "📌 先处理", "✅ 不用操作", "先处理", "不用操作", "需要你处理", "暂时不用管"}
BULLET = re.compile(r"^(?:[•·-][ \t]+|\d{1,2}(?:[.)][ \t]+|、)|[①-⑳])")
SECTION = re.compile(r"^(?:📌|✅|📧|⏰|🔎|⚠️?)\s*[^。！？\n]{1,40}$")


def report(items: Iterable[str]) -> str:
    blocks = []
    heading = False
    for item in items:
        item = re.sub(r"\n[ \t]*\n+", "\n", item.strip())
        if not item:
            continue
        if heading:
            blocks[-1] += "\n" + item
        else:
            blocks.append(item)
        heading = item.rstrip("：:") in HEADINGS or item.startswith(("Other updates · ", "其他动态 · "))
    return "\n\n".join(blocks)


def listed_reply(text: str) -> str:
    """Only top-level structured lists. Never rewrite prose, code or nested steps."""
    if "\n" not in text or chr(96) * 3 in text:
        return text
    lines = text.splitlines()
    if sum(bool(BULLET.match(x)) for x in lines) < 2:
        return text
    blocks = []
    group = []
    header = False
    for line in lines:
        if not line.strip():
            continue
        label = line.strip()
        section = label.rstrip("：:") in HEADINGS or bool(SECTION.fullmatch(line))
        if group and (section or (BULLET.match(line) and not header)):
            blocks.append("\n".join(group))
            group = []
        group.append(line.rstrip())
        header = section
    if group:
        blocks.append("\n".join(group))
    return "\n\n".join(blocks)
