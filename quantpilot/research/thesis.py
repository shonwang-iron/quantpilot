"""Bind thesis decisions to their local report. Never import a pasted response into state."""
import hashlib
import json
import re
from urllib.parse import urlsplit

from . import ai
from .industry import safe_url


def cited(research):
    known = {ai.canonical_url(s["url"]) for s in research.get("sources", []) if safe_url(s.get("url"))}
    return any(c.get("text", "").strip() and any(safe_url(u) and ai.canonical_url(u) in known
                                               for u in c.get("urls", []))
               for s in research.get("sections", []) if s.get("section") == 16 for c in s.get("claims", []))


def latest_stamp(folder):
    return max((p.name for p in folder.iterdir() if re.fullmatch(r"\d{8}T\d{12}Z", p.name)
                and not p.is_symlink() and (p/"report.json").is_file() and (p/"dashboard.html").is_file()),
               default=None)


def domain(url):
    if not safe_url(url):
        return ""
    host = urlsplit(url).hostname.lower().rstrip(".").split(".")
    suffix = ".".join(host[-2:])
    count = 3 if suffix in {"gov.tw", "com.tw", "org.tw", "edu.tw", "net.tw", "co.uk", "com.au", "co.jp"} else 2
    return ".".join(host[-count:]) if len(host) >= count else ""


def checks(events, reviews):
    rows = []
    for title in events:
        matches = [r for r in reviews if r["title"].strip().casefold() == title.strip().casefold()]
        def domains(r):
            return sorted({domain(url) for url in r.get("urls", [])} - {""})
        best = max(matches, key=lambda r: (bool(r.get("findings", "").strip()), len(domains(r))), default={})
        hosts = domains(best)
        findings = best.get("findings", "").strip()
        rows.append(dict(title=title, findings=findings, domains=hosts,
                         urls=[u for u in best.get("urls", []) if domain(u)],
                         complete=bool(findings and len(hosts) >= 2)))
    return rows


def status(state, stamp=None, fingerprint=None):
    proposal = state.get("pending") or {}
    events = list(dict.fromkeys(state.get("open_l3", []) + proposal.get("events", [])))
    rows = checks(events, proposal.get("reviews", []))
    reason = ""
    if not proposal.get("id") or not proposal.get("thesis", "").strip():
        reason = "尚無可審核草案"
    elif proposal.get("stamp") and (proposal["stamp"] != stamp or not fingerprint or
                                    proposal.get("fingerprint") != fingerprint or state.get("latest_stamp") != stamp):
        reason = "草案與目前快照版本不符，請重新研究"
    elif set(events) - set(proposal.get("events", [])) or not all(r["complete"] for r in rows):
        reason = "L3 補充研究尚未完成，無法修改正式論點"
    elif proposal.get("review_required") and (not rows or not proposal.get("review_complete")):
        reason = "L3 補充研究尚未完成，無法修改正式論點"
    return dict(ready=not reason, reason=reason, events=rows)


def verify(folder, state, token, stamp, fingerprint, *, returning=False):
    proposal = state.get("pending") or {}
    if not token or proposal.get("id") != token:
        raise ValueError("確認代碼不存在或已過期")
    bound = proposal.get("stamp")
    if bound:
        if not re.fullmatch(r"\d{8}T\d{12}Z", bound):
            raise ValueError("草案版本無效")
        path = folder / bound / "report.json"
        if path.resolve() != path.absolute() or not path.is_file():
            raise ValueError("找不到草案原始快照")
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        research = json.loads(raw).get("research") or {}
        saved = research.get("pending")
        if bound != latest_stamp(folder) or proposal.get("fingerprint") != digest:
            raise ValueError("草案與最新快照版本不符")
        if not returning and not cited(research.get("ai") or {}):
            raise ValueError("缺少同版論點依據")
        if (stamp is not None and (stamp != bound or fingerprint != digest)) or saved != {
                k: v for k, v in proposal.items() if k != "fingerprint"}:
            raise ValueError("快照或草案已變更，請重新載入")
        gate = status(state, bound, digest)
    else:
        gate = status(state)
    if not returning and not gate["ready"]:
        raise ValueError(gate["reason"])
    return proposal
