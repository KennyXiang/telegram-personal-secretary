"""Separate time pressure, importance and next action without another inference."""
import re

TRANSACTION = re.compile(
    r"收据|电子发票|支付成功|扣款成功|付款凭证|交易凭证|订单确认|购物小票|付款收据|包裹正在|物流信息|物流状态|快递通知|收款凭证|已发货|已寄出|快递到达|快递签收|快递在途|包裹送达|包裹到达|快递派送|物流更新|物流通知|配送中|派送中|已送达|已签收|待取件|取件通知|包裹已|快递已|快件已|"
    r"\b(receipt|invoice|order confirmation|payment (?:received|confirmed|successful)|"
    r"order has shipped|order confirmed|delivery scheduled|your delivery|your package|your shipment|your parcel|delivery confirmation|shipping notification|shipping confirmation|shipment (?:update|confirmation)|(?:order|package|parcel|item).{0,45}"
    r"(?:shippe?d|sent|delayed|arriving|delivered|on the way|in transit)|"
    r"tracking (?:number|update)|out for delivery|ready for pick[ -]?up|delivery update|proof of delivery)\b", re.I)
LOW = re.compile(r"周报|每周精选|每周摘要|促销|优惠券|限时折扣|普通简报|newsletter|weekly (?:digest|report|roundup|update)|"
                 r"week in review|special offer|flash sale|coupon|% off|free shipping", re.I)
EXCEPTION = re.compile(r"需你处理|必须提交|缴费截止|停课|考试改期|奖学金申请截止|付款失败|派送失败|异常登录|"
                       r"action required|payment failed|class cancelled|delivery failed|security alert|"
                       r"(?:your|tuition|assignment|application).{0,35}(?:deadline|due by|due on)", re.I)


def priority(mail, category, important, signals, vip, summary):
    subject = mail.subject.lower()
    text = subject + " " + mail.snippet[:1200].lower()
    transaction = TRANSACTION.search(subject) or (not LOW.search(subject) and TRANSACTION.search(text + " " + summary))
    if LOW.search(subject) and not transaction and not EXCEPTION.search(text) and not vip:
        if category not in ("urgent","action") or not important:
            return "ignore", False
    if transaction or vip or any(k in subject for k in signals) or EXCEPTION.search(text):
        important = True
    if important and category == "ignore":
        category = "fyi"
    return category, important


def advice(category, summary, suggestion):
    if category not in ("urgent","action"):
        return ""
    clean = " ".join(str(suggestion or "").split())[:110]
    if clean and not re.search(r"https?://|www\.|验证码|密码|转账|汇款|点击链接|已替你|已帮你", clean, re.I):
        return clean
    if any(k in summary for k in ("申请","提交","作业","材料","课程","学费","课程安排")):
        return "先核对学校系统中的截止时间和要求，建议尽早办妥，给补交或处理异常留出时间。"
    if any(k in summary for k in ("付款","扣款","账单","退款","登录")):
        return "先从官方应用核对记录，信息不符时再联系官方支持。"
    if any(k in summary for k in ("快递","包裹","派送")):
        return "先在订单页核对取件地点和时限，再决定是否改约。"
    return "先核对原信中的要求和期限，有明确截止再安排提醒。"
