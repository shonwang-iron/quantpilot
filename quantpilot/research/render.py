"""Self-contained Markdown and HTML reports."""

import html
import json
import re
from pathlib import Path

URL = re.compile(r"https://[^\s<>\x22\x27]+")


def linkify(text):
    parts, pos = [], 0
    for match in URL.finditer(text):
        url = match.group().rstrip(".,，。；）)")
        parts.append(html.escape(text[pos:match.start()]))
        safe = html.escape(url, quote=True)
        parts.append('<a href="' + safe + '" target="_blank" rel="noopener noreferrer">' + safe + "</a>")
        pos = match.start() + len(url)
    parts.append(html.escape(text[pos:]))
    return "".join(parts).replace("\n", "<br>")


def markdown(report):
    out = ["# " + report["asset"]["name"] + "（" + report["asset"]["symbol"] + "）研究報告",
           "研究日期 " + report["date"]]
    def cell(x):
        return str(x).replace("|", "\\|").replace("\n", "<br>")
    for i, section in enumerate(report["sections"], 1):
        out.append("## " + str(i) + ". " + section["title"])
        for block in section["blocks"]:
            if block["type"] == "text":
                out.append("**" + block["kind"] + "**  \n" + block["text"])
            else:
                out.append("\n".join(["| " + " | ".join(map(cell, block["headers"])) + " |",
                                     "| " + " | ".join("---" for _ in block["headers"]) + " |"] +
                                    ["| " + " | ".join(map(cell, r)) + " |" for r in block["rows"]]))
    return "\n\n".join(out) + "\n"


def reader(page):
    """Upgrade older dashboards in memory, leaving their saved snapshots untouched."""
    if 'id="qp-reader"' in page or 'id="chart-select"' not in page:
        return page
    css = Path(__file__).with_name("reader.css").read_text(encoding="utf-8")
    script = Path(__file__).with_name("reader.js").read_text(encoding="utf-8")
    page = page.replace("</head>", '<style id="qp-reader">' + css + "</style></head>", 1)
    return page.replace("</body>", "<script>" + script + "</script></body>", 1)


def dashboard(report):
    asset = report["asset"]
    title = html.escape(asset["name"] + "（" + asset["symbol"] + "）研究報告")
    sections = []
    for i, section in enumerate(report["sections"], 1):
        blocks = []
        for block in section["blocks"]:
            if block["type"] == "text":
                blocks.append("<p><small>" + html.escape(block["kind"]) + "</small><br>" +
                              linkify(block["text"]) + "</p>")
            else:
                head = "".join("<th>" + html.escape(x) + "</th>" for x in block["headers"])
                rows = "".join("<tr>" + "".join("<td>" + linkify(x) + "</td>" for x in r) + "</tr>"
                               for r in block["rows"])
                blocks.append('<div class="scroll"><table><thead><tr>' + head +
                              "</tr></thead><tbody>" + rows + "</tbody></table></div>")
        sections.append('<section id="s' + str(i) + '"><h2>' + str(i) + ". " +
                        html.escape(section["title"]) + "</h2>" + "".join(blocks) + "</section>")
    encoded = json.dumps(report["charts"], ensure_ascii=False, allow_nan=False)
    context = json.dumps(report.get("chartContext", {"date": report["date"]}), ensure_ascii=True)
    context = context.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    encoded = encoded.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    script = Path(__file__).with_name("chartbrief.js").read_text(encoding="utf-8") + "\n"
    script += Path(__file__).with_name("dashboard.js").read_text(encoding="utf-8")
    nav = " ".join('<a href="#s%d">%d</a>' % (i, i) for i in range(1, len(sections)+1))
    page = """<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>""" + title + """</title><style>
:root{color-scheme:light dark;font-family:system-ui,"Microsoft JhengHei",sans-serif}
body{margin:0;background:light-dark(#f2f5f8,#141c26);color:light-dark(#192535,#e1e8f0)}
main{max-width:1200px;margin:auto;padding:24px}h1{margin-bottom:4px}h2{font-size:1.3rem}
section,.panel{background:light-dark(white,#202c39);border:1px solid #8294a344;border-radius:12px;
padding:18px;margin:16px 0}a{color:light-dark(#075d9b,#85c8ff);overflow-wrap:anywhere}
small{color:light-dark(#476274,#afc6d8)}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}
td,th{padding:9px;border-bottom:1px solid #8294a344;text-align:left;vertical-align:top}
th{background:#8294a322;white-space:nowrap}select{font:inherit;padding:9px;width:min(100%,420px)}
.chart-brief{margin-top:12px;overflow-wrap:anywhere}.chart-brief summary{cursor:pointer;font-weight:600}
.chart-brief dl{display:grid;grid-template-columns:7em minmax(0,1fr);gap:10px}.chart-brief dd{margin:0}
svg{width:100%;height:auto;display:block}nav{display:flex;gap:10px;flex-wrap:wrap}
nav a{padding:3px 7px;border:1px solid #8294a344;border-radius:5px}p{line-height:1.65}
</style></head><body><main><h1>""" + title + "</h1><p>研究日期 " + html.escape(report["date"]) + """</p>
<div class="panel"><h2>互動圖表</h2><select id="chart-select" aria-label="選擇圖表"></select>
<p id="chart-note"></p><div id="chart-plot"></div></div><nav aria-label="章節">""" + nav + "</nav>" + \
        "".join(sections) + '<script id="chart-data" type="application/json">' + encoded + \
        '</script><script id="chart-context" type="application/json">' + context + "</script><script>" + script + "</script></main></body></html>"
    return reader(page)


def write_report(report, folder):
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
                                         encoding="utf-8")
    (folder / "report.md").write_text(markdown(report), encoding="utf-8")
    (folder / "dashboard.html").write_text(dashboard(report), encoding="utf-8")
