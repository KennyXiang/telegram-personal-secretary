import asyncio
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace

from core import settings
from core.app import App
from core.capabilities import BOOKS, PROMPTS, REQUIRES
from core.reports import listed_reply, report
from core.types import Message
from tests.test_core import FakeLLM
from channels.presentation import chunks


VERSION=BOOKS["en"].version


def test_release_coverage():
    root=PROMPTS.parent
    cfg=tomllib.loads((root/"config.example.toml").read_text(encoding="utf-8"))
    assert set(cfg["skills"]["enabled"]) <= {k for k,_,_ in BOOKS["en"].guides}
    assert REQUIRES.keys()==settings.FEATURES.keys()
    changes=(root/"CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(r"\((D\d+)\)",changes)[1]==VERSION
    ids=[[v.split(" · ")[0] for v in b.releases] for b in BOOKS.values()]
    assert ids[0]==ids[1] and len(set(ids[0]))==len(ids[0])
    en,zh=BOOKS["en"],BOOKS["zh"]
    assert [g[0] for g in en.guides]==[g[0] for g in zh.guides] and en.notes.keys()==zh.notes.keys()


def test_live_handbook(tmp_path,monkeypatch):
    monkeypatch.setenv("SECRETARY_DATA_DIR",str(tmp_path))
    monkeypatch.delenv("ASR_API_KEY",raising=False)
    monkeypatch.setenv("LLM_API_KEY","secret-for-test")
    async def check():
        a=App({"app":{"language":"zh"},"llm":{"model":"test-model","vision":True},"skills":{"enabled":["life","chat","memory"]},"admin":{"enabled":False}},True)
        await a.setup()
        a.channels.append(SimpleNamespace(name="telegram"))
        async def cmd(text):
            return await a.brain.handle(Message("telegram","7",text))
        before=await cmd("/abilities")
        assert "secret-for-test" not in before and "邮件未加载" in before
        assert "语音转写缺少服务配置" in before and "图片理解当前模型不可用" not in before
        settings.put(a.store,"assistant.voice",False)
        settings.put(a.store,"assistant.style",False)
        settings.put(a.store,"chat.enabled",False)
        a.llm.vision=False
        after=await cmd("/abilities")
        assert "语音转写已关闭" in after and "轻量排版已关闭" in after
        assert "主动聊天已关闭" in after and "图片理解当前模型不可用" in after
        assert "D19" in await cmd("/updates D19") and "D18" not in await cmd("/updates D19")
        assert "没有这个版本" in await cmd("/updates D9999")
        assert VERSION in a.brain.system_prompt() and "D17 · " not in a.brain.system_prompt()
        llm=FakeLLM(a.store,[{"content":"好"},{"content":"已读取"}])
        a.brain.llm=llm
        await cmd("最近好忙")
        assert "本机能力手册" not in str(llm.seen[0])
        await cmd("你最近更新了什么功能？")
        assert "本机能力手册" in str(llm.seen[1]) and "D18 · " in str(llm.seen[1])
        await llm.close()
        await a.llm.close()
        a.store.close()
    asyncio.run(check())


def test_blocks():
    assert report(["📌 今天","• 交材料\n建议：先核对","• 取快递","","⏰ 今天的提醒","• 出门"]) == (
        "📌 今天\n• 交材料\n建议：先核对\n\n• 取快递\n\n⏰ 今天的提醒\n• 出门")
    source="📌 先处理\n\n• 申请：查看回信\n建议先核对日期\n• 兑换码：查订单\n✅ 不用操作\n• 退款甲：已申请\n• 退款乙：到账"
    out=listed_reply(source)
    assert out=="📌 先处理\n• 申请：查看回信\n建议先核对日期\n\n• 兑换码：查订单\n\n✅ 不用操作\n• 退款甲：已申请\n\n• 退款乙：到账"
    assert listed_reply(out)==out


def test_normal_chat_and_pagination():
    for t in ["好的～","这个好玩\n\n你看这个","收到\n• 只一条",chr(96)*3+"\n- a\n- b\n"+chr(96)*3]:
        assert listed_reply(t)==t
    text="一"*30+"\n\n"+"二"*12+"\n建议："+ "三"*14
    pieces=list(chunks(text,50))
    assert pieces[0].endswith("\n\n") and "".join(pieces)==text
