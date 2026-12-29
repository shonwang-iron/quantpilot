"""Local outbound permissions and allowlisted diagnostic fields."""
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
import os
import urllib.request
from urllib.parse import urlsplit


DESTINATIONS = {
    "market": frozenset(("openapi.twse.com.tw", "www.twse.com.tw", "query1.finance.yahoo.com",
                         "query2.finance.yahoo.com", "api.finmindtrade.com", "finnhub.io",
                         "fred.stlouisfed.org", "www.sec.gov", "data.sec.gov", "news.google.com",
                         "www.reddit.com", "www.yuantaetfs.com", "www.ssga.com", "www.ishares.com",
                         "investor.vanguard.com", "www.invesco.com")),
    "ai": frozenset(("api.openai.com",)),
    "updates": frozenset(("raw.githubusercontent.com",)),
}


@dataclass(frozen=True)
class Approval:
    consent: bool
    current: bool = True
    paid: bool = False

    def require(self, purpose, url, *, custom_host=None, paid=False):
        if (self.consent is not True or self.current is not True or (paid and self.paid is not True)
                or os.getenv("QUANTPILOT_OFFLINE") == "1"):
            raise ValueError("未授權連線、環境已失效或已設定離線模式")
        target = urlsplit(url)
        hosts = {custom_host} if purpose == "custom" else DESTINATIONS.get(purpose, ())
        if (target.scheme != "https" or not target.hostname or target.hostname not in hosts
                or target.netloc.lower() not in (target.hostname, target.hostname+":443")
                or target.fragment or "\\" in url or any(ord(c) < 32 for c in url)):
            raise ValueError("來源主機或通訊協定未授權")
        return target.hostname


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def open_request(request, timeout):
    return urllib.request.build_opener(NoRedirect).open(request, timeout=timeout)


class RateLimited(ValueError):
    def __init__(self, delay):
        self.delay = delay
        super().__init__(f"來源限流，至少等待 {delay} 秒後再手動測試")


def retry_seconds(value):
    try:
        if value and value.strip().isdigit():
            return max(1,int(value.strip()[:10]))
        return max(1, math.ceil((parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds()))
    except (TypeError,AttributeError,ValueError,OverflowError):
        return 60


def diagnostic(operation, **values):
    result = dict(operation=operation if operation in DESTINATIONS or operation == "custom" else "local")
    for key in ("attempts", "received", "retryAfter", "status", "elapsedMs"):
        if type(values.get(key)) is int and values[key] >= 0:
            result[key] = values[key]
    return result


def progress(line):
    # Child output can include provider responses, credentials or paths.
    for prefix in ("正在辨識", "正在更新公開資料", "正在進行網路 AI 研究", "正在補充研究",
                   "部分來源無法取得", "研究報告已儲存", "研究評分", "待確認論點代碼"):
        if line.startswith(prefix):
            return prefix
    return None
