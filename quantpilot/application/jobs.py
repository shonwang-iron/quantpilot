"""Durable local health checks. The V1 and V2 routes share one worker."""
import re

from ..quant import catalog


class Conflict(ValueError):
    pass


def submit(center, items, key):
    fingerprint = catalog.digest(items)
    ident = catalog.digest(["health-v2", key])[:32]
    with center.lock:
        if center.folder(ident).exists():
            job = center.read(ident)
            if job.get("requestDigest") != fingerprint:
                raise Conflict()
            return center.view(job)
        if center.running():
            raise Conflict()
        return center.exchange(dict(op="start", items=items), identity=(ident, fingerprint))


def transition(center, ident, operation, key):
    with center.lock:
        job = center.read(ident)
        if job["kind"] != "health" or "requestDigest" not in job:
            raise KeyError(ident)
        if operation == "status":
            return center.view(job)
        action = catalog.digest([operation, key])
        if action in job.get("actions", ()):
            return center.view(job)
        state = job["state"]
        if operation == "cancel" and state in ("cancelling", "cancelled", "completed"):
            return center.view(job)
        if operation == "resume" and (center.running() or state not in ("paused", "cancelled", "interrupted")):
            raise Conflict()
        if len(job.get("actions", ())) >= 128:
            raise Conflict()
        return center.exchange(dict(op=operation, id=ident), action=action)


def cleanup(folder, job):
    """Only discard unpublished outputs. Keep inputs and verified checkpoints for resume."""
    for path in folder.iterdir():
        if re.fullmatch(r"[a-f0-9]{32}\.tmp", path.name):
            path.unlink(missing_ok=True)
    for i, row in enumerate(job["items"]):
        if not row.get("digest"):
            (folder / f"{i}.json").unlink(missing_ok=True)
