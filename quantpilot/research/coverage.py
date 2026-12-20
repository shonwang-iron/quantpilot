"""Source capability and observed evidence are independent."""
import os
from . import etf, issuers


def matrix(asset, data, cutoff, errors):
    from .feeds import PRODUCTION
    result = []
    stock, fund_mode = asset["type"] == "股票", asset["type"] == "ETF"
    region = asset["market"]
    fund, inputs = data.get("fund", {}), data.get("inputs", {})
    local = data.get("industry") or {}
    auto = data.get("public_series", [])
    supplied = local.get("indicators", [])

    def add(name, mode, status, explanation):
        result.append(dict(name=name, mode=mode, status=status if mode != "不適用" else "—",
                           detail=explanation if mode != "不適用" else "此類標的不採用"))

    def observed(records):
        return (f"{len(records)} 筆 · 最近 {max(r['period'] for r in records)}" if records else "尚無觀測")

    sector = [r for r in auto if r["metric"] in ("產業成長", "供給")]
    available = stock and (region == "TW" or asset["symbol"] in PRODUCTION)
    add("產業公開序列", "自動可取" if available else "需補充" if stock else "不適用",
        observed(sector), ("證交所月營收按產業彙總，隨研究累積" if region == "TW" else
        "FRED 美國產出代理序列" if available else "可補充產業指標") + "。不代替三季營收評分")
    add("產業季營收年增", "需補充" if stock else "不適用", observed(local.get("series", [])),
        "在產業研究補充三個連續季度及發布日期")
    for metric in ("評級", "市場預期"):
        records = [r for r in auto+supplied if r["metric"] == metric]
        mode = "需補充" if stock else "不適用"
        if stock and region == "US":
            mode = "自動可取" if os.getenv("FINNHUB_API_KEY") else "需權限"
            if any(e.startswith("Finnhub "+metric) and ("403" in e or "401" in e or "權限" in e) for e in errors):
                mode = "需權限"
        add("分析師"+metric, mode, observed(records), ("美股 Finnhub 需設定 FINNHUB_API_KEY 且有對應權限。" if region == "US" else "") +
            "可由產業資料補充，保留量尺、資料期與來源")
    identity = issuers.identify(asset) if fund_mode else None
    adapter = (identity or {}).get("adapter")
    issuer = (identity or {}).get("issuer", "發行商未核對")
    ref = fund.get("holdings_evidence") or {}
    total = sum(etf.exposures(fund).values())
    add("發行商與持股", ("自動可取" if adapter else "需補充") if fund_mode else "不適用",
        issuer + (f" · 可識別權重 {total:.2f}%" if total else " · 權重未知"),
        (ref.get("published") or "日期未知")+"。"+("僅計已揭露部位，未補足至 100%" if adapter else
         "可用 inputs.json 補充發行商原文與持股，待核實" if identity else "未建立代號對照，停用自動持股與匯入"))
    stats, reason = etf.benchmark_check(fund, inputs, cutoff, asset["currency"], region) if fund_mode else (None, "")
    add("含息追蹤基準", "需補充" if fund_mode else "不適用", "已核對" if stats else "不可比較", reason)
    fee, fee_ref = etf.fee_info(fund, inputs, cutoff, asset["currency"]) if fund_mode else (None, {})
    profile = fund.get("profile", {})
    add("基金年度總費用率", ("自動可取" if adapter == "ishares" else "需補充") if fund_mode else "不適用",
        ("尚無總費用率" if fee is None else f"{fee:g}%") + (" · 生效日未知" if fee is not None and not fee_ref.get("published") else ""),
        "經理費及保管費不能取代總費用率。可補充 inputs.json 的 expense_pct")
    add("經理費與保管費", ("自動可取" if adapter == "yuanta" else "需補充") if fund_mode else "不適用",
        "已有揭露" if profile.get("management") or profile.get("custody") else "待核對", "依發行商規則及費率級距解讀")
    for row in result:
        label = {"產業公開序列": "產業公開序列", "分析師評級": "Finnhub 評級",
                 "分析師市場預期": "Finnhub 市場預期"}.get(row["name"])
        if label and any(e.startswith(label) for e in errors):
            row["detail"] += "。本次查詢失敗，如有紀錄則沿用已存資料"
    return result
