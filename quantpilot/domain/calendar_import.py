"""Reviewed, additive calendar revisions. Never fetch a URL or edit prior rows."""
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

HOSTS = {"TW": {"www.twse.com.tw", "openapi.twse.com.tw"},
         "US": {"www.nyse.com", "www.nasdaq.com"}}


def digest(value):
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256(text.encode()).hexdigest()


def validate(change, last):
    market = change["market"]
    url = urlsplit(change["source"])
    published = datetime.fromisoformat(str(change["published_at"]).replace("Z", "+00:00"))
    if (published.utcoffset() is None or url.scheme != "https" or not url.path.strip("/")
            or url.netloc not in HOSTS.get(market, ()) or not re.fullmatch("[a-f0-9]{64}", change["evidence"])):
        raise ValueError("請核對交易所網址、公告時間與原始檔雜湊")
    rows = change["days"]
    if not isinstance(rows, dict) or not rows:
        raise ValueError("日曆異動不可空白")
    years = set()
    for stamp, state in rows.items():
        day = date.fromisoformat(stamp)
        if day.isoformat() != stamp or day.year < 2016 or day.year > last[market]+1:
            raise ValueError("日期須為既有年度或緊接的下一年")
        if state not in ("開市", "休市") and not (market == "US" and state == "半日市"):
            raise ValueError("不支援的交易時段")
        years.add(day.year)
    year = last[market]+1
    if year in years:
        length = (date(year+1, 1, 1) - date(year, 1, 1)).days
        if sum(stamp.startswith(str(year)+"-") for stamp in rows) != length:
            raise ValueError("延伸年度須逐日列出，未核對日期維持未知")
        last[market] = year


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("日曆欄位或交易日重複")
    return result


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def restore(path, base, calendars):
    data = read(path)
    if (not isinstance(data, dict) or data.get("base") != base or Path(path).name != digest(data)+".json"
            or not data.get("changes")):
        raise ValueError("日曆版本或內容雜湊不符")
    last = {m: max(years) for m, years in calendars.items()}
    states = {}
    for change in data["changes"]:
        validate(change, last)
        states.update({(change["market"], d): s for d, s in change["days"].items()})
    for m, end in last.items():
        for y in range(max(calendars[m])+1, end+1):
            calendars[m][y] = ""
    return data, states


def preview(change, evidence, clock):
    if set(change) != {"market", "published_at", "source", "days"}:
        raise ValueError("預期 market、published_at、source、days")
    if not evidence:
        raise ValueError("需提供原始公告檔")
    change = dict(change, evidence=sha256(evidence).hexdigest())
    validate(change, {m: max(years) for m, years in clock.CALENDARS.items()})
    previous = clock.REVISION
    packet = dict(base=previous["base"], changes=[*previous["changes"], change])
    diff = []
    for stamp, state in sorted(change["days"].items()):
        old = clock.status(date.fromisoformat(stamp), change["market"])
        if old != state:
            diff.append(dict(day=stamp, before=old, after=state))
    if not diff:
        raise ValueError("沒有日曆差異")
    return packet, dict(parent=clock.VERSION, market=change["market"], changes=diff,
                        source=change["source"], evidence=change["evidence"], approval=digest(packet))


def save(packet, approval, folder):
    if approval != digest(packet):
        raise ValueError("核准碼與預覽不符")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (approval+".json")
    with path.open("x", encoding="utf-8") as handle:
        json.dump(packet, handle, ensure_ascii=False, sort_keys=True)
    return path
