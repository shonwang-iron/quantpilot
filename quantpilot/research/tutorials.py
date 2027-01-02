"""Serve only the bundled lesson assets, outside the in-memory UI bundle."""

import os
from pathlib import Path
import re

ROOT = Path(__file__).parent / "tutorials"
MEDIA = {
    f"/tutorials/{episode}/{episode}{suffix}": mime
    for episode in ("EP01", "EP02", "EP03")
    for suffix, mime in (
        ("-master.mp4", "video/mp4"),
        ("-cover.png", "image/png"),
        (".zh-TW.vtt", "text/vtt; charset=utf-8"),
        (".json", "application/json"),
    )
}


def byte_range(value, size):
    """Inclusive bounds for a single browser seek, or None for an invalid range."""
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", value, re.I)
    if not match:
        return None
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    elif last:
        start = max(0, size - int(last))
        end = size - 1
    else:
        return None
    return (start, end) if start <= end else None


def serve(handler, path):
    mime = MEDIA.get(path)
    if not mime:
        return handler.send(404, b"", "text/plain")
    try:
        stream = (ROOT / path.removeprefix("/tutorials/")).open("rb")
    except OSError:
        return handler.send(404, b"", "text/plain")
    with stream:
        size = os.fstat(stream.fileno()).st_size
        requested = handler.headers.get("Range")
        start, end = 0, size - 1
        if requested is not None:
            bounds = byte_range(requested, size)
            if bounds is None:
                handler.send_response(416)
                handler.send_header("Content-Range", f"bytes */{size}")
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            start, end = bounds
        remaining = end - start + 1
        handler.send_response(206 if requested is not None else 200)
        if requested is not None:
            handler.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        handler.send_header("Content-Type", mime)
        handler.send_header("Accept-Ranges", "bytes")
        handler.send_header("Content-Length", str(remaining))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("X-Content-Type-Options", "nosniff")
        try:
            handler.end_headers()
            stream.seek(start)
            while remaining:
                block = stream.read(min(remaining, 128 * 1024))
                if not block:
                    break
                handler.wfile.write(block)
                remaining -= len(block)
        except ConnectionError:
            # Seeking or closing the player can interrupt an earlier request.
            handler.close_connection = True
