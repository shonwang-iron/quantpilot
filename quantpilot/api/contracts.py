"""Strict request DTOs. Never reflect untrusted input in an error response."""
from dataclasses import dataclass
from datetime import date, datetime
import re

ERRORS = {
    "INVALID_LAYOUT": (400, "版面版本、欄位、圖表或日期無效，保留原版面"),
    "LAYOUT_CONFLICT": (409, "版面已更新，請重新讀取或另存到其他位置"),
    "INVALID_REQUEST": (400, "請核對欄位、型別及格式"),
    "INVALID_RANGE": (400, "日期區間須為起日含、迄日不含"),
    "FORBIDDEN": (403, "工作階段或來源驗證失敗"),
    "NOT_FOUND": (404, "找不到本環境的資源"),
    "SNAPSHOT_CHANGED": (409, "快照或查詢條件已變更，請重新查詢"),
    "STALE_SESSION": (409, "環境已切換，請重新載入"),
    "JOB_CONFLICT": (409, "工作狀態或冪等鍵衝突"),
    "TOO_LARGE": (413, "超過請求大小或筆數上限"),
    "UNSUPPORTED_BASIS": (422, "價格口徑、時區或粒度不適用"),
    "INVALID_SNAPSHOT": (422, "快照無法核對"),
    "RATE_LIMITED": (429, "已達本機查詢上限，請稍後重試"),
    "UNAVAILABLE": (503, "本機資源暫時無法讀取"),
}
ZONES = {"TW": "Asia/Taipei", "US": "America/New_York"}
KEY = re.compile(r"(?:TW|US)-[A-Z0-9][A-Z0-9.\-]{0,19}")
STAMP = re.compile(r"[0-9]{8}T[0-9]{12}Z")


class Problem(Exception):
    def __init__(self, code="INVALID_REQUEST", field=None):
        self.code, self.field = code, field
        self.status, self.message = ERRORS[code]
        super().__init__(code)

    def response(self, request_id):
        return self.status, dict(requestId=request_id, error=dict(
            code=self.code, field=self.field, retryable=self.status in (429, 503), message=self.message))


def fields(value, allowed):
    if not isinstance(value, dict) or value.keys() - set(allowed):
        raise Problem()


@dataclass(frozen=True)
class Query:
    symbols: list
    versions: dict
    start: date
    end: date
    basis: str
    rev: int
    limit: int
    as_of: datetime | None
    linked: bool = False
    workspace: bool = False
    comparison: bool = False

    @classmethod
    def parse(cls, body):
        fields(body, ("symbols", "versions", "range", "interval", "basis", "asOf", "rev", "limit", "cursor", "linked", "workspace", "comparison"))
        workspace = body.get("workspace", False)
        if type(workspace) is not bool or (workspace and (not body.get("linked") or "asOf" in body)):
            raise Problem(field="workspace")
        linked = body.get("linked", False)
        if type(linked) is not bool or (linked and not workspace and body.get("basis") != "adjusted"):
            raise Problem(field="linked")
        symbols, versions = body.get("symbols"), body.get("versions")
        if not isinstance(symbols, list) or not symbols or not all(
                isinstance(k, str) and KEY.fullmatch(k) and ".." not in k for k in symbols):
            raise Problem(field="symbols")
        if workspace and len(symbols) != 1:
            raise Problem(field="symbols")
        limit, rev = body.get("limit", 500), body.get("rev", 0)
        if type(limit) is not int or limit < 1 or type(rev) is not int or rev < 0:
            raise Problem()
        if len(symbols) > 20 or limit > 2000:
            raise Problem("TOO_LARGE")
        if len(set(symbols)) != len(symbols) or not isinstance(versions, dict) or set(symbols) != versions.keys():
            raise Problem(field="versions")
        if not all(isinstance(v, str) and STAMP.fullmatch(v) for v in versions.values()):
            raise Problem(field="versions")
        if body.get("interval") != "1d" or body.get("basis") not in ("raw", "adjusted"):
            raise Problem("UNSUPPORTED_BASIS", "basis")
        window = body.get("range")
        if not isinstance(window, dict):
            raise Problem("INVALID_RANGE", "range")
        fields(window, ("from", "toExclusive", "exchangeZone"))
        try:
            a, b = (date.fromisoformat(window[k]) for k in ("from", "toExclusive"))
            if a >= b or a.isoformat() != window["from"] or b.isoformat() != window["toExclusive"]:
                raise ValueError
        except (TypeError, KeyError, ValueError):
            raise Problem("INVALID_RANGE", "range") from None
        if "exchangeZone" in window and any(window["exchangeZone"] != ZONES[k[:2]] for k in symbols):
            raise Problem("UNSUPPORTED_BASIS", "exchangeZone")
        as_of = None
        if "asOf" in body:
            try:
                as_of = datetime.fromisoformat(body["asOf"].replace("Z", "+00:00"))
                if not as_of.tzinfo:
                    raise ValueError
            except (AttributeError, TypeError, ValueError):
                raise Problem(field="asOf") from None
        comparison = body.get("comparison", False)
        if type(comparison) is not bool or comparison and linked:
            raise Problem(field="comparison")
        if comparison and (body["basis"] != "adjusted" or len({s[:2] for s in symbols}) != 1):
            raise Problem("UNSUPPORTED_BASIS", "comparison")
        return cls(symbols, versions, a, b, body["basis"], rev, limit, as_of, linked, workspace, comparison)
