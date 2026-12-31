from channels.presentation import chunks, entities, reaction, units
from channels.telegram import Telegram
from core import settings
from tests.test_core import env, run


LINKS = {"商店订单 详情": "https://shop.example/orders/1", "商店订单": "https://shop.example/orders",
         "购买 记录": "https://games.example/history", "邮箱 收件箱": "https://mail.example/"}


def extract(text, item):
    a = item["offset"]
    b = a + item["length"]
    return text.encode("utf-16-le")[2*a:2*b].decode("utf-16-le")


def test_readable_mail():
    text = ("📌 先处理\n• 客服回信：核对编号REF-12345-AB。\n• 兑换码：去 商店订单 详情 核对。\n"
            "✅ 不用操作\n退款已发起，可查 购买记录。邮箱 收件箱。")
    items = entities(text,links=LINKS)
    assert [extract(text,x) for x in items if x["type"]=="bold"]==["📌 先处理","客服回信","兑换码","✅ 不用操作"]
    assert [extract(text,x) for x in items if x["type"]=="code"]==["REF-12345-AB"]
    assert [extract(text,x) for x in items if x["type"]=="text_link"]==["商店订单 详情","购买记录"]
    assert all(a["offset"]+a["length"]<=b["offset"] for a,b in zip(items,items[1:]))
    assert entities(text,False)==[]
    assert not any("url" in x for x in entities(text))


def test_untrusted_input():
    text = "• 商店订单：<a href='https://invalid.example'>入口</a> [link](https://invalid.example) 商店订单"
    assert [x["url"] for x in entities(text,links=LINKS) if "url" in x]==["https://shop.example/orders"]
    assert not entities('<a href="https://invalid.example">领奖</a>')


def test_long_message():
    text="🍎"*2010+"末尾"
    parts=list(chunks(text))
    assert "".join(parts)==text and all(units(x)<=4000 for x in parts)


def test_reaction_intent():
    for s in ("谢啦！","谢谢助手～","收到啦","好的。","👌","👍","😂","❤️","🥺","辛苦啦"):
        assert reaction(s), s
    for s in ("谢谢，帮我查邮件","好的？","👌 下午两点提醒我","今天有点不开心","好像不行","/mail"):
        assert reaction(s) is None


def test_sticker_and_fallback(env):
    bot=Telegram("fake","7",env[0],LINKS)
    calls=[]
    async def api(method,**kw):
        calls.append((method,kw))
        if method=="setMessageReaction":
            raise RuntimeError("telegram setMessageReaction: 400")
    async def receive(m):
        calls.append(("task",m.text))
    bot._api=api
    sticker={"sticker":{"file_id":"test","emoji":"😂"},"message_id":4}
    run(bot.receive(sticker,"7",receive))
    assert calls[0][0]=="setMessageReaction" and calls[1][1]["text"]=="😁"
    run(bot.receive({"text":"/sticker","reply_to_message":sticker},"7",receive))
    assert calls[-1][0]=="sendSticker" and calls[-1][1]["sticker"]=="test"
    run(bot.receive({"text":"收到，谢谢，帮我安排一下"},"7",receive))
    assert ("task","收到，谢谢，帮我安排一下") in calls
    run(bot.close())


def test_fallback_keeps_controls(env):
    bot=Telegram("fake","7",env[0],LINKS)
    calls=[]
    async def api(method,**kw):
        calls.append(kw)
        if "entities" in kw:
            raise RuntimeError("telegram sendMessage: 400")
    bot._api=api
    run(bot.send("📌 先处理\n• 收据：去 商店订单",buttons=[("确认","abc")]))
    assert len(calls)==2 and "entities" not in calls[1]
    assert calls[1]["reply_markup"]==calls[0]["reply_markup"]
    assert calls[1]["link_preview_options"]["is_disabled"]
    run(bot.send("待确认 · 写入日记\n内容 · 邮箱 收件箱"))
    assert len(calls)==3 and "entities" not in calls[-1]
    settings.put(env[0],"assistant.shortcuts",False)
    run(bot.send("去 邮箱 收件箱"))
    assert "entities" not in calls[-1]
    run(bot.close())


def test_media_download(env):
    import httpx
    bot=Telegram("fake","7",env[0])
    async def api(method,**kw):
        return {"file_path":"photos/1.jpg"}
    def serve(request):
        assert request.url.path=="/file/botfake/photos/1.jpg"
        return httpx.Response(200,content=b"image")
    async def check():
        await bot.http.aclose()
        bot._api=api
        bot.http=httpx.AsyncClient(transport=httpx.MockTransport(serve))
        assert await bot.media({"file_id":"x"})==b"image"
        await bot.close()
    run(check())
