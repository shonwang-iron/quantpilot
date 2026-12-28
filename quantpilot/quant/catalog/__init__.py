"""Local immutable daily data, source responses and execution history."""
import hashlib
import json
import platform
import sqlite3
import uuid
import zlib
from contextlib import closing, contextmanager
from ...domain.ports import now
from ...domain.manifest import build as run_manifest
from ...domain.price_basis import factor
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
 id TEXT PRIMARY KEY, started TEXT NOT NULL, finished TEXT, status TEXT NOT NULL,
 settings TEXT NOT NULL, asset TEXT, parent TEXT REFERENCES runs(id),
 dataset TEXT REFERENCES datasets(id), result TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS objects(
 id TEXT PRIMARY KEY, content_zlib BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS datasets(
 id TEXT PRIMARY KEY, manifest TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sources(
 version TEXT PRIMARY KEY, metadata TEXT NOT NULL, raw TEXT REFERENCES objects(id)
);
CREATE TABLE IF NOT EXISTS sessions(
 calendar TEXT NOT NULL, market TEXT NOT NULL, day TEXT NOT NULL, status TEXT NOT NULL,
 timezone TEXT NOT NULL, opens TEXT, closes TEXT, PRIMARY KEY(calendar, market, day)
);
CREATE TABLE IF NOT EXISTS versions(
 run_id TEXT NOT NULL REFERENCES runs(id), series TEXT NOT NULL, version TEXT NOT NULL,
 previous TEXT, PRIMARY KEY(run_id, series)
);
CREATE TABLE IF NOT EXISTS bars(
 version TEXT NOT NULL, day TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL,
 volume REAL, adjusted REAL, factor REAL, basis TEXT, PRIMARY KEY(version, day)
);
CREATE TABLE IF NOT EXISTS actions(
 version TEXT NOT NULL, event_id TEXT NOT NULL, kind TEXT NOT NULL, ex_date TEXT,
 amount REAL, ratio TEXT, announced TEXT, record_date TEXT, payment_date TEXT,
 PRIMARY KEY(version, event_id)
);
CREATE TABLE IF NOT EXISTS observations(
 run_id TEXT NOT NULL REFERENCES runs(id), ordinal INTEGER NOT NULL, category TEXT NOT NULL,
 revision TEXT NOT NULL, metric TEXT, period TEXT, available_utc TEXT, payload TEXT NOT NULL,
 PRIMARY KEY(run_id, ordinal)
);
CREATE INDEX IF NOT EXISTS observations_period ON observations(category, metric, period, available_utc);
CREATE TABLE IF NOT EXISTS memberships(
 run_id TEXT NOT NULL REFERENCES runs(id), as_of TEXT NOT NULL, published TEXT NOT NULL,
 symbol TEXT NOT NULL, weight REAL NOT NULL, complete INTEGER NOT NULL, PRIMARY KEY(run_id, symbol)
);
CREATE TABLE IF NOT EXISTS frozen_inputs(
 version TEXT PRIMARY KEY REFERENCES objects(id), asset TEXT NOT NULL, stamp TEXT NOT NULL,
 run_id TEXT NOT NULL REFERENCES runs(id), created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ledgers(
 run_id TEXT PRIMARY KEY REFERENCES runs(id), version TEXT NOT NULL REFERENCES frozen_inputs(version),
 result_id TEXT NOT NULL REFERENCES objects(id)
);
CREATE TABLE IF NOT EXISTS web_backtests(
 run_id TEXT PRIMARY KEY REFERENCES runs(id), version TEXT NOT NULL REFERENCES frozen_inputs(version),
 asset TEXT NOT NULL, result_id TEXT NOT NULL REFERENCES objects(id), title TEXT, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS validation_trials(
 run_id TEXT NOT NULL REFERENCES runs(id), ordinal INTEGER NOT NULL, payload TEXT NOT NULL,
 PRIMARY KEY(run_id,ordinal)
);
CREATE TABLE IF NOT EXISTS validation_folds(
 run_id TEXT NOT NULL REFERENCES runs(id), ordinal INTEGER NOT NULL, boundaries TEXT NOT NULL,
 checksum TEXT NOT NULL, PRIMARY KEY(run_id,ordinal)
);
CREATE TABLE IF NOT EXISTS holdouts(
 run_id TEXT PRIMARY KEY REFERENCES web_backtests(run_id), asset TEXT NOT NULL, start TEXT NOT NULL,
 end TEXT NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS holdout_access(
 run_id TEXT NOT NULL REFERENCES web_backtests(run_id), action TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS signal_inputs(
 run_id TEXT PRIMARY KEY REFERENCES runs(id), asset TEXT NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS signal_reviews(
 run_id TEXT NOT NULL REFERENCES runs(id), asset TEXT NOT NULL, event TEXT NOT NULL, label TEXT NOT NULL,
 PRIMARY KEY(run_id,event)
);
CREATE TABLE IF NOT EXISTS forecast_studies(
 run_id TEXT PRIMARY KEY REFERENCES runs(id), asset TEXT NOT NULL,
 version TEXT NOT NULL REFERENCES frozen_inputs(version), result TEXT NOT NULL REFERENCES objects(id),
 created TEXT NOT NULL, term TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS forecasts(
 id TEXT PRIMARY KEY, asset TEXT NOT NULL, run_id TEXT NOT NULL REFERENCES runs(id),
 version TEXT NOT NULL REFERENCES frozen_inputs(version), payload TEXT NOT NULL, checksum TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS forecast_asset ON forecasts(asset);
CREATE TABLE IF NOT EXISTS settlements(
 id TEXT PRIMARY KEY, forecast_id TEXT NOT NULL REFERENCES forecasts(id),
 previous TEXT REFERENCES settlements(id), run_id TEXT NOT NULL REFERENCES runs(id),
 version TEXT NOT NULL REFERENCES frozen_inputs(version), payload TEXT NOT NULL, checksum TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS settlement_chain ON settlements(forecast_id,ifnull(previous,''));
CREATE TABLE IF NOT EXISTS forecast_reviews(
 id TEXT PRIMARY KEY, forecast_id TEXT NOT NULL REFERENCES forecasts(id),
 run_id TEXT NOT NULL REFERENCES runs(id), payload TEXT NOT NULL, checksum TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS review_forecast ON forecast_reviews(forecast_id);
CREATE TABLE IF NOT EXISTS forward_log(
 id TEXT PRIMARY KEY, asset TEXT NOT NULL, lane TEXT NOT NULL, previous TEXT REFERENCES forward_log(id),
 run_id TEXT NOT NULL UNIQUE REFERENCES runs(id), payload TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS forward_chain ON forward_log(asset,lane,ifnull(previous,''));
CREATE INDEX IF NOT EXISTS runs_asset ON runs(asset, status, finished);
"""


# Protect originals, revisions and notes from ordinary edits, including SQL REPLACE.
for _table in ("forecasts", "settlements", "forecast_reviews", "forward_log"):
    for _action in ("UPDATE", "DELETE", "INSERT"):
        _when = (f" WHEN EXISTS (SELECT 1 FROM {_table} WHERE id=NEW.id)" if _action=="INSERT" else "")
        if _table=="settlements" and _action=="INSERT":
            _when += (" OR EXISTS (SELECT 1 FROM settlements WHERE forecast_id=NEW.forecast_id "
                      "AND ifnull(previous,'')=ifnull(NEW.previous,''))")
        if _table=="forward_log" and _action=="INSERT":
            _when += (" OR EXISTS (SELECT 1 FROM forward_log WHERE run_id=NEW.run_id OR "
                      "(asset=NEW.asset AND lane=NEW.lane AND ifnull(previous,'')=ifnull(NEW.previous,'')))")
        SCHEMA += (f"CREATE TRIGGER IF NOT EXISTS protect_{_table}_{_action} BEFORE {_action} ON {_table}"
                   f"{_when} BEGIN SELECT RAISE(ABORT,'append only'); END;\n")


def path(root):
    root = Path(root).resolve()
    base = root.parent if root.name == "research_output" else root
    return base / "quant_output" / "catalog.sqlite3"


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(data):
    return hashlib.sha256(encode(data).encode()).hexdigest()


@contextmanager
def execution(root, settings):
    db = path(root)
    db.parent.mkdir(parents=True, exist_ok=True)
    ident = uuid.uuid4().hex
    try:
        with closing(sqlite3.connect(db, timeout=10)) as con:
            from .recovery import upgrade
            upgrade(con, db)
            with con:
                con.execute("INSERT INTO runs(id, started, status, settings) VALUES (?, ?, 'running', ?)",
                            (ident, now(), encode(dict(settings, python=platform.python_version()))))
            try:
                yield con, ident
            except BaseException as exc:
                con.rollback()
                with con:
                    con.execute("UPDATE runs SET finished=?, status='failed', error=? WHERE id=?",
                                (now(), type(exc).__name__, ident))
                raise
            with con:
                con.execute("UPDATE runs SET finished=?, status='success' WHERE id=?", (now(), ident))
    except sqlite3.Error as exc:
        raise OSError(f"無法更新本機研究目錄 {db}，{exc}") from exc


def archive(con, raw):
    checksum = hashlib.sha256(raw).hexdigest()
    if not con.execute("SELECT 1 FROM objects WHERE id=?", (checksum,)).fetchone():
        con.execute("INSERT INTO objects VALUES (?, ?)", (checksum, zlib.compress(raw)))
    return checksum


def events(key, source):
    unique = {}
    for item in source.get("actions") or []:
        kind, value = item.get("kind"), item.get("value")
        if kind not in ("dividends", "splits"):
            continue
        event = dict(kind=kind, ex_date=item.get("date"), amount=value if kind == "dividends" else None,
                     ratio=value if kind == "splits" else None, announced=item.get("announced"),
                     record_date=item.get("record_date"), payment_date=item.get("payment_date"))
        if 'currency' in item:
            event['currency'] = item['currency']
        ident = digest([key, event])
        unique[ident] = dict(event, id=ident)
    return sorted(unique.values(), key=lambda e: (e["ex_date"] or "", e["id"]))


def observations(run, records, disclosure=None):
    """Append audit records in the same transaction as the input dataset."""
    con, ident = run
    con.executemany("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?)", (
        (ident, i, r["category"], r["id"], r.get("metric"), r.get("period"), r.get("availableUtc"),
         encode(r)) for i, r in enumerate(records)))
    if disclosure:
        con.executemany("INSERT INTO memberships VALUES (?,?,?,?,?,?)", (
            (ident, disclosure["date"], disclosure["published"], symbol, weight, disclosure["complete"])
            for symbol, weight in disclosure["weights"].items()))


def record(run, key, stamp, data, series, refs, cache, calendar, horizon, schedule):
    """Called inside the run transaction before publishing the report."""
    con, ident = run
    con.execute("BEGIN IMMEDIATE")
    region = key.split("-", 1)[0]
    if not con.execute("SELECT 1 FROM sessions WHERE calendar=? AND market=? LIMIT 1",
                       (calendar, region)).fetchone():
        con.executemany("INSERT INTO sessions VALUES (?,?,?,?,?,?,?)",
                        ((calendar, region, *row) for row in schedule))
    parent = con.execute("SELECT id, dataset FROM runs WHERE asset=? AND status='success' AND dataset IS NOT NULL "
                         "ORDER BY finished DESC LIMIT 1", (key,)).fetchone()
    inherited = {}
    if parent:
        saved = con.execute("SELECT manifest FROM datasets WHERE id=?", (parent[1],)).fetchone()
        for source in json.loads(saved[0])["sources"]:
            if source["raw"] and source["obtained"]:
                inherited[source["url"], source["obtained"]] = source["raw"]
    parent = parent[0] if parent else None
    previous = dict(con.execute("SELECT series, version FROM versions WHERE run_id=?", (parent,)))
    sources = []
    for ref in refs:
        meta = {k: ref.get(k) for k in ("title", "source", "url", "series", "published", "event_date",
                                        "obtained", "official")}
        raw = cache.get(meta["url"])
        meta["raw"] = inherited.get((meta["url"], meta["obtained"]))
        if not meta["raw"] and isinstance(raw, bytes):
            meta["raw"] = archive(con, raw)
        version = digest(meta)
        con.execute("INSERT OR IGNORE INTO sources VALUES (?,?,?)", (version, encode(meta), meta["raw"]))
        meta["version"] = version
        sources.append(meta)
    versions = {"input": archive(con, encode(data).encode())}
    for name, (rows, ref) in series.items():
        if not rows:
            continue
        version = versions[name] = digest([key, name, ref.get("url"), rows])
        if not con.execute("SELECT 1 FROM bars WHERE version=? LIMIT 1", (version,)).fetchone():
            con.executemany("INSERT INTO bars VALUES (?,?,?,?,?,?,?,?,?,?)", (
                (version, r["date"], r.get("open"), r.get("high"), r.get("low"), r["close"],
                 r.get("volume"), r["adjusted"], factor(r), r.get("adjustment_basis") or
                 ("unknown" if r.get("unadjusted") else "provider")) for r in rows))
    history = series["prices"][1]
    actions = events(key, history)
    version = versions["actions"] = digest([key, history.get("url"), isinstance(history.get("actions"), list), actions])
    con.executemany("INSERT OR IGNORE INTO actions VALUES (?,?,?,?,?,?,?,?,?)", (
        (version, e["id"], e["kind"], e["ex_date"], e["amount"], e["ratio"], e["announced"],
         e["record_date"], e["payment_date"]) for e in actions))
    manifest = dict(asset=key, calendar=calendar, versions=versions, sources=sources,
                    usage="本機研究，使用與再散布依各來源條款")
    dataset = digest(manifest)
    con.execute("INSERT OR IGNORE INTO datasets VALUES (?,?)", (dataset, encode(manifest)))
    con.executemany("INSERT INTO versions VALUES (?,?,?,?)",
                    ((ident, name, v, previous.get(name)) for name, v in versions.items()))
    location = f"{key}/{stamp}/report.json"
    settings = json.loads(con.execute("SELECT settings FROM runs WHERE id=?", (ident,)).fetchone()[0])
    settings["runManifest"] = run_manifest(dict(settings, calendar=calendar,
        config=dict(key=key, horizon=horizon, no_ai=settings.get("no_ai"))),
        versions, dict(engine="research", version=settings.get("version")))
    con.execute("UPDATE runs SET asset=?, parent=?, dataset=?, result=?, settings=? WHERE id=?",
                (key, parent, dataset, location, encode(dict(settings, horizon=horizon)), ident))
    return dict(run=ident, runManifest=settings["runManifest"], parent=parent, dataset=dataset, versions=versions, previous=previous,
                calendar=calendar, sources=len(sources), archived=sum(bool(s["raw"]) for s in sources))
