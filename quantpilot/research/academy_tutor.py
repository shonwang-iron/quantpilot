"""Opt-in chart tutor. The preview is the exact request body, never an editable prompt."""
import hashlib
import json
import os
import urllib.request
from ..infra import policy

from .academy_cases import VERSION, frame

ENDPOINT = "https://api.openai.com/v1/responses"
RULE = ("以繁體中文用三句解釋這兩根日 K 的開收、相對前收與限制。逐句標 [教材] 或 [圖表]。"
        "只能引用輸入版本的資料。資料缺漏請指出，不得預測、交易建議、補造數值或引用其他來源。")
LESSON = ("實體連接開收，影線延伸到最高最低。盤中漲跌與相對前收的基準不同。"
          "量價同向無法證明成因。缺量不推算，原始價格未校正公司行動。")


def preview(room, data):
    visible = frame(room.get(data, "replay"))
    bars = visible["bars"][-2:]
    evidence = dict(version=VERSION, lesson="39.3", material=LESSON, source="合成" if visible["name"] == "合成行情"
                    else "本機已公開回測", currency=visible["currency"], bars=bars)
    text = json.dumps(evidence, ensure_ascii=False, allow_nan=False)
    payload = dict(model=os.environ.get("OPENAI_RESEARCH_MODEL", "gpt-6.3-astra"), store=False,
                   input=[dict(role="system", content=RULE), dict(role="user", content=text)])
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    fingerprint = hashlib.sha256(body.encode()).hexdigest()
    now, before = bars[-1], bars[-2]
    daily = (now["close"]/before["close"]-1)*100
    intra = (now["close"]/now["open"]-1)*100
    note = f"本根開盤到收盤 {intra:+.2f}%，相較前收 {daily:+.2f}%。"
    if any(b["volume"] is None for b in bars):
        note += "成交量缺漏，無法比較量能。"
    ticket = room.put("preview", (data["ticket"], fingerprint, body), 300)
    return dict(ticket=ticket, fingerprint=fingerprint, body=body, endpoint=ENDPOINT,
                available=bool(os.getenv("OPENAI_API_KEY")), local=note, lesson=LESSON, version=VERSION)


def approve(room, data):
    if data.get("consent") is not True or set(data) != {"op", "consent", "ticket", "fingerprint"}:
        raise ValueError("請核對內容並同意本次外傳")
    source, fingerprint, body = room.get(data, "preview", consume=True)
    room.get({"ticket": source}, "replay")
    if fingerprint != data["fingerprint"]:
        raise ValueError("送出內容已改變，請重新預覽")
    return fingerprint, body


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def explain(fingerprint, body):
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        raise ValueError("未設定 OPENAI_API_KEY，請使用本機解說")
    request = urllib.request.Request(ENDPOINT, data=body.encode(), headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        policy.Approval(True, paid=True).require("ai", ENDPOINT, paid=True)
        with urllib.request.build_opener(NoRedirect).open(request, timeout=40) as response:
            doc = json.loads(response.read(256 * 1024))
        text = "\n".join(part["text"] for item in doc["output"] if item.get("type") == "message"
                         for part in item["content"] if part.get("type") == "output_text")
        if (doc.get("status") == "completed" and 0 < len(text) <= 1200
                and "[教材]" in text and "[圖表]" in text and "://" not in text):
            return dict(fingerprint=fingerprint, explanation=text)
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        pass
    raise ValueError("無法取得附同版引用的解說，請使用本機解說")
