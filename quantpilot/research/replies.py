"""Parse external replies as unverified data and render a small, safe Markdown subset."""

import html
import json
import re
from .industry import safe_url
from .quality import day


TEXT = ("摘要", "基本面", "產業展望", "事件與情緒", "技術面", "投資論點", "補充回答", "資料日期", "幣別")
CLAIM = {"指標": "", "期間": "", "數值": None, "單位": "", "來源": ""}
LISTS = ("利多", "風險", "來源")
PROOF = dict.fromkeys(("立場","來源","原件","片段","發布日","可用時間"), "")
SCENARIO = {"月數": 12, "類型": "基準", "價格下限": None, "價格上限": None, "假設": ""}
FORMATS = {"text": "純文字", "markdown": "Markdown", "json": "結構化 JSON"}


def instruction(output, key):
    if output != "json":
        return "請使用" + FORMATS[output] + "回覆，註明標的與資料日期。"
    shape = {"標的": key, **dict.fromkeys(TEXT, ""), "主張": [CLAIM], "論證": [PROOF], "情境": [SCENARIO], **{k: [] for k in LISTS}}
    return ("僅回傳單一 JSON 物件，保留以下欄名。標的和摘要必填，其他缺資料用空字串或空陣列。"
            "利多、風險和來源各為字串陣列，來源每筆為完整 HTTPS 網址。其他文字欄請用字串。"
            "資料日期填快照日期 YYYY-MM-DD，幣別與快照一致。主張限已發生的數據，逐筆填入快照指標名"
            "（例如收盤價、營收或 EPS）、期末日期、數字、原單位及原文 HTTPS 網址，缺資料填空陣列。"
            "論證請針對投資論點分列支持與反證，立場填支持或反證，來源及最初原件填 HTTPS 網址，來源也須列入來源陣列。"
            "片段填簡短原文，發布日填 YYYY-MM-DD，可用時間填含時區的 ISO 8601 時間，缺證請留空陣列。"
            "情境每筆含月數（1、3、6、12、36）、類型（樂觀、基準、悲觀）、假設及同幣別價格上下限，"
            "區間無依據時兩端都填 null。此為格式範例，請勿照抄數值。\n" +
            json.dumps(shape, ensure_ascii=False))


def parse(answer, kind, key):
    if not isinstance(kind, str) or kind not in FORMATS:
        raise ValueError("回覆格式無效")
    if kind != "json":
        return None
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", answer, re.I | re.S)
    try:
        obj = json.loads(fenced[1] if fenced else answer)
    except (ValueError, RecursionError) as exc:
        raise ValueError("JSON 格式錯誤，請檢查括號、引號與逗號，或改用純文字保存") from exc
    if not isinstance(obj, dict) or obj.get("標的") != key:
        raise ValueError(f"JSON 的「標的」必須是 {key}")
    unknown = set(obj) - {"標的", "情境", "主張", "論證", *TEXT, *LISTS}
    if unknown:
        raise ValueError("無法辨識的 JSON 欄位：" + "、".join(sorted(unknown))[:120])
    if any(not isinstance(obj.get(k, ""), str) for k in TEXT) or not obj.get("摘要", "").strip():
        raise ValueError("請提供非空白的摘要，基本面、產業展望與投資論點須為字串")
    for k in LISTS:
        items = obj.get(k, [])
        if not isinstance(items, list) or any(not isinstance(v, str) or not v.strip() for v in items):
            raise ValueError(k + "必須是字串陣列")
    if obj.get("資料日期") and day(obj["資料日期"]) != obj["資料日期"]:
        raise ValueError("資料日期須為 YYYY-MM-DD")
    proof = obj.get("論證", [])
    if not isinstance(proof, list) or len(proof)>40 or any(
            not isinstance(r,dict) or set(r)!=set(PROOF) or not all(isinstance(v,str) for v in r.values())
            for r in proof):
        raise ValueError("論證限 40 筆，請依範例填寫立場、來源、原件、片段、發布日與可用時間")
    claims = obj.get("主張", [])
    if not isinstance(claims, list) or len(claims) > 100:
        raise ValueError("主張限 100 筆以內的陣列")
    for r in claims:
        if (not isinstance(r, dict) or set(r) != set(CLAIM)
                or any(not isinstance(r[k], str) or not r[k].strip() for k in CLAIM if k != "數值")
                or type(r["數值"]) not in (int, float) or not -1e100 < r["數值"] < 1e100
                or not safe_url(r["來源"])):
            raise ValueError("主張須含指標、期間、有限數值、單位與 HTTPS 來源")
    for source in obj.get("來源", []):
        if not safe_url(source):
            raise ValueError("來源須為完整 HTTPS 網址")
    if not isinstance(obj.get("情境", []), list):
        raise ValueError("情境須為陣列")
    seen = set()
    for case in obj.get("情境", []):
        if not isinstance(case, dict) or set(case) != set(SCENARIO):
            raise ValueError("情境每筆須含月數、類型、價格下限、價格上限及假設")
        period, name = case["月數"], case["類型"]
        if (type(period) is not int or period not in (1, 3, 6, 12, 36) or
                name not in ("樂觀", "基準", "悲觀") or (period, name) in seen):
            raise ValueError("情境的期間、類型無效或重複")
        seen.add((period, name))
        if not isinstance(case["假設"], str) or not case["假設"].strip():
            raise ValueError("請說明每個情境的假設")
        lo, hi = case["價格下限"], case["價格上限"]
        if lo is None and hi is None:
            continue
        if not all(type(n) in (int, float) and 0 <= n < 1e100 for n in (lo, hi)) or lo > hi:
            raise ValueError("情境價格須為非負數且下限不可超過上限，無資料請兩端填 null")
    try:
        json.dumps(obj, ensure_ascii=False).encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("JSON 中含有無效的 Unicode 字元") from exc
    return obj


def inline(text):
    safe = html.escape(text)
    safe = re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", safe)
    return re.sub(r"`([^`\n]+)`", r"<code>\1</code>", safe)


def markdown(text):
    """Only insert fixed tags. No raw HTML, embedded resources or executable links."""
    lines = text.splitlines()
    out, i = [], 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line:
            continue
        if line.startswith("```"):
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            out.append("<pre>" + html.escape("\n".join(code)) + "</pre>")
        elif "|" in line and i < len(lines) and "|" in lines[i] and all(
                re.fullmatch(r":?-{3,}:?", s.strip()) for s in lines[i].strip().strip("|").split("|")):
            i += 1
            rows = [line]
            while i < len(lines) and "|" in lines[i]:
                rows.append(lines[i].strip())
                i += 1
            out.append('<div class="scroll"><table>')
            for j, row in enumerate(rows):
                tag = "th" if j == 0 else "td"
                out.append("<tr>" + "".join(f"<{tag}>{inline(c.strip())}</{tag}>"
                                            for c in row.strip("|").split("|")) + "</tr>")
            out.append("</table></div>")
        elif match := re.match(r"^#{1,6}\s+(.+)", line):
            out.append("<h4>" + inline(match[1]) + "</h4>")
        elif match := re.match(r"^([-*+]|\d+\.)\s+(.+)", line):
            tag = "ol" if match[1].endswith(".") else "ul"
            pattern = r"^\d+\.\s+(.+)" if tag == "ol" else r"^[-*+]\s+(.+)"
            out.append(f"<{tag}><li>" + inline(match[2]) + "</li>")
            while i < len(lines) and (more := re.match(pattern, lines[i].strip())):
                out.append("<li>" + inline(more[1]) + "</li>")
                i += 1
            out.append(f"</{tag}>")
        else:
            out.append("<p>" + inline(line) + "</p>")
    return "".join(out)


def render(answer, kind, key, currency):
    if kind == "markdown":
        return markdown(answer)
    if kind == "json":
        try:
            obj = parse(answer, kind, key)
        except ValueError:
            pass  # Keep damaged or older entries readable as escaped text.
        else:
            parts = []
            for label in (*TEXT, "主張", "論證", "情境", *LISTS):
                if not obj.get(label):
                    continue
                parts.append("<h4>" + label + "</h4>")
                if label in TEXT:
                    parts.append("<p>" + html.escape(obj[label]) + "</p>")
                elif label == "主張":
                    for r in obj[label]:
                        parts.append("<p>" + html.escape(" · ".join(str(r[k]) for k in CLAIM)) + "</p>")
                elif label == "論證":
                    for r in obj[label]:
                        parts.append("<p>" + html.escape(" · ".join(r[k] for k in PROOF)) + "</p>")
                elif label == "情境":
                    for case in obj[label]:
                        price = ("未估價" if case["價格下限"] is None else
                                 f"{obj.get('幣別') or currency} {case['價格下限']}～{case['價格上限']}")
                        parts.append("<p>" + html.escape(
                            f"{case['月數']} 個月 · {case['類型']} · {price}　{case['假設']}") + "</p>")
                else:
                    parts.append("<ul>" + "".join("<li>" + html.escape(s) + "</li>" for s in obj[label]) + "</ul>")
            return "".join(parts)
    return '<p style="white-space:pre-wrap;overflow-wrap:anywhere">' + html.escape(answer) + "</p>"
