"""Telegram text entities. No markup interpreter, model-provided URLs or link previews."""
import re

LINKS = {
    "Walmart 订单": "https://www.walmart.com/orders",
    "Walmart 订单详情": "https://www.walmart.com/orders",
    "Steam 购买记录": "https://store.steampowered.com/account/history/",
    "Gmail 收件箱": "https://mail.google.com/mail/",
    "Google Play 控制台": "https://play.google.com/console/",
}
LABEL = re.compile("|".join(re.escape(k).replace(r"\ ",r"[ \t]*") for k in sorted(LINKS,key=len,reverse=True)),re.I)
HEAD = re.compile(r"(?m)^(?:[📌✅📧⏰⚠🔎🏋🟢🔴🟡]\ufe0f?[ \t]*[^\n]{1,24}|先处理|需要你处理|不用操作|已处理|暂时不用管|今天截止|建议先处理)[：:]?[ \t]*$")
ITEM = re.compile(r"(?m)^(?:[•·-] |\d{1,2}[.)、] ?)([^：:\n]{2,22})[：:]")
CASE = re.compile(r"(?<![A-Za-z0-9])CAS-[A-Za-z0-9-]{5,50}(?![A-Za-z0-9])")
SYMBOLS = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27bf\ufe0f\u200d\s]+")
ACK = re.compile(r"(?:好[的哒嘞呀哦吧啦啊]?|收到(?:了|啦)?|明白了?|知道啦?|行[的吧]?|嗯+|ok(?:ay)?|可以了|没问题|了解了?|👌|👍🏻?)",re.I)
THANKS = re.compile(r"(?:多谢|感谢|谢+|辛苦了?)(?:你|助手|啦|了|呀|啊|哦|哇|哈|~|～)*")


def reaction(text):
    s = text.strip().rstrip("！!。.,，~～❤️🥰🙏👍 ").strip()
    if THANKS.fullmatch(s) or text.strip() in ("❤","❤️","🫶","🥰","🙏"):
        return "❤"
    if ACK.fullmatch(s) or s in ("收到啦","好滴","好哇","好嘞收到","知道了","明白啦","没问题啦"):
        return "👍"
    if re.fullmatch(r"(?:哈{2,}|笑死我?了?|😂|🤣)+",s):
        return "😁"
    if re.fullmatch(r"(?:😭|😢|🥺|😞)+",s):
        return "😢"
    if text.strip() in ("😡","😠","🤬","👎","💔","😩","😔"):
        return "😢"
    if text.strip() and SYMBOLS.fullmatch(text):
        return "👍" if "👍" in text or "👌" in text else "❤"
    return None


def units(s):
    return len(s.encode("utf-16-le"))//2


def chunks(text, limit=4000):
    start = 0
    while start < len(text):
        end = min(start+limit,len(text))
        while units(text[start:end]) > limit:
            end -= (units(text[start:end])-limit+1)//2
        if end < len(text):
            mid = start + (end-start)//2
            paragraph = text.rfind("\n\n",mid,end)
            if paragraph >= mid:
                end = paragraph + 2
            elif (br := text.rfind("\n",mid,end)) >= mid:
                end = br + 1
        piece = text[start:end]
        if piece.strip():
            yield piece
        start = end


def entities(text, style=True, shortcuts=True, used=None):
    used = set() if used is None else used
    spans = []

    def add(match, kind, group=0, **fields):
        a,b = match.span(group)
        if any(x < b and a < y for x,y,_ in spans):
            return False
        spans.append((a,b,{"type":kind,**fields}))
        return True

    if shortcuts:
        for m in LABEL.finditer(text):
            if len(used)>=2:
                break
            url = next(v for k,v in LINKS.items() if k.replace(" ","").casefold()=="".join(m[0].split()).casefold())
            if url not in used and add(m,"text_link",url=url):
                used.add(url)
    if style:
        for pattern,kind,group,cap in ((HEAD,"bold",0,3),(ITEM,"bold",1,4),(CASE,"code",0,2)):
            for m in pattern.finditer(text):
                if add(m,kind,group):
                    cap -= 1
                if not cap:
                    break
    return [dict(data,offset=units(text[:a]),length=units(text[a:b])) for a,b,data in sorted(spans)]
