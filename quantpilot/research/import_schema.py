"""Field catalogue shared by the desktop form, CSV templates and row validator."""
from datetime import date, datetime
import math
import re
from urllib.parse import urlsplit

from . import availability, holdings, industry, sessions

FUND_TYPES = ('etf', 'fees', 'nav', 'index')

KINDS = dict(prices="日線", actions="公司行動", facts="財報", etf="ETF 持股", fees="ETF 費率",
             nav="基金淨值", index="指數", industry="產業序列", news="新聞與事件")
COMMON = "market symbol source url file_id obtained version_id"
SCHEMAS = {
    "prices":"date product open high low close currency basis volume volume_unit adjusted factor action_check reviewed",
    "actions":"date kind amount currency ratio payment_date reinvest reviewed",
    "facts":"period start metric value unit published_at available_at revised_at reviewed",
    "etf":"date component weight published_at complete available_at sector component_name reviewed",
    "fees":"date metric value unit published_at available_at reviewed",
    "nav":"date value currency return_basis benchmark published_at available_at reviewed",
    "index":"date value currency return_basis benchmark published_at available_at reviewed",
    "industry":"industry period metric value unit published_at available_at revised_at reviewed",
    "news":"published published_at available_at event_date title summary text tags review sample_status reviewed",
}
KEYS = dict(prices="date", actions="date kind", facts="period metric", etf="date component",
            fees="date metric", nav="date return_basis", index="date return_basis",
            industry="industry period metric", news="published url file_id title")
# label, requirement, unit or rule, example, alternate headings
FIELDS = {
    "market":("市場","必填","TW 或 US","TW","交易所"),
    "symbol":("代號","必填","文字，保留前導零","0050","股票代號|證券代號|ticker|code"),
    "source":("來源","必填","來源名稱","發行商","資料來源|來源名稱"),
    "url":("原始網址","條件必填","HTTPS 或填檔案識別碼，新聞必填","https://example.org/report","來源網址|來源連結|source_url"),
    "file_id":("檔案識別碼","條件必填","沒有原始網址時必填","report-01","file"),
    "obtained":("取得時間","選填","來源實際取得時間，日線補足需填","2025-08-01T17:00:00+08:00","acquired_at|obtained_at"),
    "version_id":("版本","條件必填","修訂或歷史訊號需填","v2","版本編號|version"),
    "date":("日期","必填","交易日、基準日或生效日","2025-08-01","交易日|交易日期|基準日|生效日|trade_date|effective_date"),
    "product":("商品類型","必填","股票、ETF、指數","ETF","標的類型|type"),
    "open":("開盤價","必填","價格或點數","100","開盤"),
    "high":("最高價","必填","價格或點數","102","最高"),
    "low":("最低價","必填","價格或點數","99","最低"),
    "close":("收盤價","必填","價格或點數","101","收盤"),
    "currency":("幣別","必填","TWD、USD，指數可用點數","TWD","貨幣"),
    "basis":("價格口徑","必填","原始或還原，OHLC 填未還原價","原始","price_basis"),
    "volume":("成交量","條件必填","股票與 ETF 必填，非負數","10000","成交股數"),
    "volume_unit":("量單位","條件必填","股、張、單位，指數可不適用","股","成交量單位"),
    "adjusted":("還原價","條件必填","還原行情填此欄或因子","101","還原收盤價|adj_close|adj close"),
    "factor":("還原因子","條件必填","還原價 ÷ 原始收盤價","1","adjustment_factor"),
    "action_check":("公司行動核對","選填","補足需確認無事件，否則只供參考","無事件",""),
    "kind":("行動類型","必填","股息或分割","股息","類型|action_type"),
    "amount":("金額","條件必填","每股股息","2.5","股息"),
    "ratio":("分割比例","條件必填","新股數 ÷ 舊股數，亦可填 2:1","2","split_ratio"),
    "payment_date":("入帳日","條件必填","股息再投入時必填","2025-08-15","pay_date"),
    "reinvest":("再投入","選填","是或否","否","股息再投入"),
    "reviewed":("已核對原件","選填","是或否。補量、股息及財報需核對官方原件、網址、文件編號、版本及取得時間","否",""),
    "start":("期間起日","選填","成長策略須提供單季起日 YYYY-MM-DD","2025-04-01","period_start"),
    "period":("報告期","必填","YYYY-MM-DD、YYYY-MM 或 YYYY-Qn","2025-Q2","期間|期末日"),
    "metric":("指標","必填","指標或費率名稱","營收","指標名稱"),
    "value":("數值","必填","依單位或報酬口徑","2.4","值|費率|淨值|點位"),
    "unit":("單位","必填","費率以 % 表示","%",""),
    "published_at":("發布時間","必填","含時區，持股填揭露時間","2025-08-01T16:00:00+08:00","揭露時間|disclosed_at"),
    "available_at":("可用時間","選填","有歷史證據才填，含時區","2025-08-01T16:05:00+08:00","歷史可得時間|historical_available_at"),
    "revised_at":("修訂時間","選填","修訂須填版本與含時區時間","2025-08-02T12:00:00+08:00","revision_at"),
    "benchmark":("追蹤指數","條件必填","ETF 含息配對需和快照指數名稱相同","示例指數","benchmark_name"),
    "sector":("成分產業","選填","成分股所屬產業","半導體",""),
    "component_name":("成分名稱","選填","成分股名稱","示例公司",""),
    "component":("成分識別碼","必填","文字代號或 ISIN","2330","成分股代號|holding"),
    "weight":("權重","必填","%，0 至 100","12.3","權重(%)|weight_pct"),
    "complete":("完整揭露","必填","是或否","否","是否完整揭露"),
    "return_basis":("報酬口徑","必填","價格或含息","含息",""),
    "industry":("產業","必填","產業名稱","半導體","name"),
    "published":("發布日","必填","交易所當地日期","2025-08-01","發布日期"),
    "event_date":("事件日","選填","可核對的實際日期","2025-07-31","事件日期"),
    "title":("標題","條件必填","無內文時填標題或摘要","營運公告",""),
    "summary":("摘要","條件必填","無內文時填標題或摘要","發布營收",""),
    "text":("內文","條件必填","內文或標題、摘要","公開公告內容","內容"),
    "tags":("事件標籤","選填","多個標籤以逗號分隔","財報",""),
    "sample_status":("取樣狀態","選填","僅確認當天查無新聞時填「已查無新聞」，其餘留空","","coverage_status"),
    "review":("人工複核","選填","獨立註記，不視為官方證實","待查",""),
}


def fields(kind):
    result = []
    for key in (COMMON+" "+SCHEMAS[kind]).split():
        label, rule, unit, example, other = FIELDS[key]
        if kind in ("nav","index","fees") and key == "published_at":
            rule, unit = "條件必填", "核對原件需填，含時區"
        if kind == "fees" and key == "date":
            label = "生效日"
        if kind == "fees" and key == "metric":
            example = "年度總費用率"
        if kind == "industry" and key == "period":
            example = "2025-Q2"
        if kind == "industry" and key == "available_at":
            rule = "條件必填"
        if kind == "industry" and key == "metric":
            example = "產業營收年增率"
        if kind == "industry" and key == "unit":
            unit, example = "景氣序列使用 %", "%"
        if kind in ("industry", "news") and key == "reviewed":
            unit = "核對原件後填是，需網址、文件、版本、可用及取得時間"
        if kind in FUND_TYPES and key == "reviewed":
            unit = "是或否。須核對來源網址、文件編號、版本、發布及取得時間"
        if kind == "prices" and key == "date":
            label = "交易日"
        if kind == "actions" and key == "currency":
            rule, unit = "條件必填", "股息須填市場幣別"
        if kind == "news" and key in ("url","available_at"):
            rule = "必填"
        if kind=="news" and key=="published_at":
            rule, unit = "選填", "含時區，可用來核對發布日"
        if kind=="news" and key=="published":
            rule, unit = "條件必填", "未提供發布時間時必填"
        result.append(dict(key=key, label=label, rule=rule, unit=unit, example=example,
                           aliases=[key,label,FIELDS[key][0]]+other.split("|")))
    return result


def normalize(kind, raw, now):
    """Return canonical fields and all actionable field errors, without guessing unknown times."""
    errors = {}
    row = {}

    def error(k, reason):
        errors.setdefault(k, reason)

    def require(k):
        if not row.get(k):
            error(k, "缺少必要欄位或空值")
        return row.get(k)

    for f in fields(kind):
        k = f["key"]
        v = raw.get(k)
        if v is not None and str(v).strip():
            if k in ("symbol","component") and not isinstance(v,str):
                error(k,"代號請用文字，避免前導零遺失")
            row[k] = str(v).strip()
        if f["rule"] == "必填":
            require(k)
    for k in ("market","symbol","currency"):
        if k in row:
            row[k] = row[k].upper()
    market = row.get("market")
    if market not in ("TW","US"):
        error("market","市場請填 TW 或 US")
    if not re.fullmatch(r"[A-Z0-9^][A-Z0-9.^-]{0,19}",row.get("symbol","")) or ".." in row["symbol"]:
        error("symbol","請核對文字代號")
    if row.get("url"):
        if not industry.safe_url(row["url"]):
            error("url","請提供不含登入資訊的 HTTPS 來源網址")
    elif not row.get("file_id"):
        error("file_id","請提供來源網址或檔案識別碼")

    times = {}
    for k in ("date","start","payment_date","published","event_date"):
        if k in row:
            try:
                if date.fromisoformat(row[k]).isoformat() != row[k]:
                    raise ValueError
            except ValueError:
                error(k,"日期不存在，請填 YYYY-MM-DD 的有效日期")
    period = None
    if "period" in row:
        try:
            period = availability.period_end(row["period"])
        except ValueError:
            period = None
        if not period or not re.fullmatch(r"\d{4}-(Q[1-4]|\d\d(-\d\d)?)",row["period"]):
            error("period","請填有效日期、月份或季度")
    for k in ("obtained","published_at","available_at","revised_at"):
        if k in row:
            try:
                t = datetime.fromisoformat(row[k].replace("Z","+00:00"))
                if not t.tzinfo or not 1900 <= t.year <= 2200:
                    raise ValueError
                times[k] = t
                if t > now:
                    error(k,"時間不得晚於現在")
            except ValueError:
                error(k,"請填含時區的 ISO 8601 時間")
    if row.get("revised_at"):
        require("version_id")
    last = None
    for k in ("published_at","revised_at","available_at","obtained"):
        if k in times:
            if last and times[k] < last:
                error(k,"不可早於前一個發布、修訂或可用時間")
            last = times[k]
    if market in ("TW","US"):
        def local(t):
            return sessions.local_clock(t.isoformat(),market).date().isoformat()
        if kind=="news":
            if "published_at" in times:
                if row.setdefault("published",local(times["published_at"]))!=local(times["published_at"]):
                    error("published","發布日與發布時間的市場當地日期不符")
            else:
                require("published")
        if kind!="fees" and "published_at" in times and local(times["published_at"]) < (period or row.get("date","")):
            error("published_at","發布時間不得早於報告期末或基準日")
        if "available_at" in times and local(times["available_at"]) < row.get("published",""):
            error("available_at","可用時間不得早於發布日")
        if row.get("published","") > local(now):
            error("published","發布日不得晚於今天")
    for k in ("volume","open","high","low","close","adjusted","factor","value","weight","amount","ratio"):
        if k not in row:
            continue
        try:
            if k=="ratio" and re.fullmatch(r"\d+(?:\.\d+)?:\d+(?:\.\d+)?",row[k]):
                a,b = map(float,row[k].split(":"))
                if b<=0:
                    raise ValueError
                n = a/b
            else:
                n = float(row[k])
            if not math.isfinite(n) or abs(n)>1e18:
                raise ValueError
            row[k] = n
            if k == "volume" and n < 0:
                error(k,"成交量不得為負")
            if k not in ("volume","value","weight") and n <= 0:
                error(k,"必須為正數")
        except ValueError:
            error(k,"請填有效數字")
            row.pop(k)
    for k in ("complete","reinvest","reviewed"):
        if k in row:
            flags = {"是":True,"否":False,"true":True,"false":False,"1":True,"0":False}
            if row[k].lower() not in flags:
                error(k,"請填是或否")
            row[k] = flags.get(row[k].lower())
    index = kind == "index" or row.get("product") == "指數"
    currency = "TWD" if market=="TW" else "USD"
    if "currency" in row and row["currency"] != currency and not (index and row["currency"] in ("點數","POINTS")):
        error("currency","請核對市場幣別 "+currency)
    day = row.get("date")
    if kind == "prices":
        if row.get("action_check") and row["action_check"] not in ("無事件","有事件","未核對"):
            error("action_check","請選填無事件、有事件或未核對")
        if row.get("product") not in ("股票","ETF","指數"):
            error("product","請填股票、ETF 或指數")
        if day and "date" not in errors and market in ("TW","US"):
            if not sessions.verified(day,market):
                error("date","非交易日或日曆未涵蓋")
            elif sessions.boundary(day,market) > times.get("obtained", now):
                error("obtained" if "obtained" in times else "date","尚未收盤或取得時間過早")
        if all(k in row for k in ("open","close","high","low")):
            if row["high"] < max(row["open"],row["close"]):
                error("high","最高價低於開盤或收盤價")
            if row["low"] > min(row["open"],row["close"]):
                error("low","最低價高於開盤或收盤價")
        if not index and "volume" not in row:
            error("volume","股票與 ETF 需成交量")
        if (not index or "volume" in row) and row.get("volume_unit") not in ("股","張","單位"):
            error("volume_unit","請指定成交量單位")
        if row.get("basis") not in ("原始","還原"):
            error("basis","請填原始或還原")
        if row.get("basis")=="還原" and not (row.get("adjusted") or row.get("factor")):
            error("adjusted","還原行情需填還原價或因子")
        if "factor" in row and "close" in row:
            expected = row["factor"]*row["close"]
            if not math.isclose(row.setdefault("adjusted",expected),expected,rel_tol=1e-5):
                error("factor","還原因子與還原價不符")
    elif kind == "actions":
        if row.get("kind") in ("股息","dividends"):
            row["kind"] = "dividends"
            require("amount")
            require("currency")
            if row.get("reinvest"):
                require("payment_date")
            if row.get("payment_date","9999") < (day or ""):
                error("payment_date","入帳日不得早於生效日")
        elif row.get("kind") in ("分割","splits"):
            row["kind"] = "splits"
            require("ratio")
        else:
            error("kind","請填股息或分割")
    elif kind == "etf" and not 0 <= row.get("weight",-1) <= 100:
        error("weight","權重必須介於 0 至 100%")
    elif kind == "fees" and (row.get("unit")!="%" or not 0<=row.get("value",-1)<=100):
        error("value","費率請使用 0 至 100 的百分比，單位填 %")
    elif kind in ("nav","index"):
        if row.get("value",0)<=0:
            error("value","淨值或點位須為正數")
        if row.get("return_basis") not in ("價格","含息"):
            error("return_basis","請填價格或含息")
    elif kind == "news" and row.get("sample_status"):
        if row["sample_status"] != "已查無新聞" or not row.get("reviewed"):
            error("sample_status","僅接受核對原件後的「已查無新聞」")
        if any(row.get(k) for k in ("text","title","summary","event_date","review")):
            error("sample_status","查無新聞的覆蓋日不得含新聞內文、標題、事件日或分類")
    elif kind == "news" and not any(row.get(k) for k in ("text","title","summary")):
        error("text","請提供內文、標題或摘要")
    if kind=="facts" and period and row.get("start","")>period:
        error("start","期間起日不得晚於報告期末")
    if row.get("reviewed") and market in ("TW","US"):
        for k in ("url","file_id","version_id","obtained"):
            require(k)
        if kind == "industry":
            require("available_at")
            if (row.get("metric") not in ("產業營收年增率","營收年增率","revenue_yoy")
                    or row.get("unit")!="%" or row.get("value",0)<-100):
                error("metric","景氣序列需產業營收年增率，單位 % 且不得低於 -100")
            if (not period or industry.quarter(dict(period=period)) is None
                    or len(row["period"]) == 7 and "-Q" not in row["period"]):
                error("period","請填 YYYY-Qn 或季末日期，不能用月度序列替代")
        elif kind == "news":
            if not row.get("sample_status"):
                require("title")
        elif kind in FUND_TYPES:
            require("published_at")
            if kind in ("nav", "index"):
                require("benchmark")
            if kind != "index" and not holdings.issuer_matches(dict(row, type="ETF", symbol=row.get("symbol","")), row):
                error("url","持股、費率與淨值需使用對應發行商原始網址")
        elif row.get("url") and "url" not in errors and not primary_link(row):
            error("url","原件須來自同市場交易所、公開資訊觀測站、SEC 或支援的公司官網")
        if kind=="facts":
            require("available_at")
            if not availability.units(row,market):
                error("unit","回測補件須使用指標對應單位及市場幣別")
        if kind=="actions" and row.get("kind")=="dividends":
            paid = require("payment_date")
            if paid and "obtained" in times and paid > local(times["obtained"]):
                error("payment_date","入帳證據取得時須已實際支付")
        if kind=="prices" and (row.get("volume_unit") not in ("股","單位") or
                               not row.get("volume") or not row["volume"].is_integer()):
            error("volume","核對成交量需正整數股或單位，不自動換算張數")
    return row, errors


def primary_link(row):
    """Scope manual review to known original hosts. A hostname alone never confirms content."""
    host = urlsplit(row["url"]).hostname or ""
    domains = ("sec.gov","nyse.com","nasdaq.com") if row["market"]=="US" else ("twse.com.tw","tpex.org.tw")
    if (row["market"],row.get("symbol")) == ("TW","2330"):
        domains += ("tsmc.com",)
    return any(host==domain or host.endswith("."+domain) for domain in domains)
