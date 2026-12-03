"""fan-out helpers: shard a file list, batch it, resume from a jsonl file, run batches over a thread pool.

a batch is a list of items. an item is a file name (str) or a path. a path is keyed by its file name.
the client (emberfleet.client) is imported only by ref_parts and photo_parts, so the rest of this module works
without it.
"""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def _key(item):
    """the key a row for this item carries in its "file" field"""
    if isinstance(item, str):
        return item
    return getattr(item, "name", None) or str(item)


def shard_items(names, shard="0/1"):
    """keep index i where i % n == shard_index, for a shard spec 'i/n'. '0/1' keeps everything."""
    try:
        i, n = (int(x) for x in shard.split("/"))
    except ValueError:
        raise ValueError(f"shard must look like 'i/n', got {shard!r}") from None
    if n < 1 or not 0 <= i < n:
        raise ValueError(f"shard {shard!r} is out of range")
    return [x for k, x in enumerate(names) if k % n == i]


def make_batches(items, size):
    """split items into consecutive lists of at most size. an empty input gives []."""
    if size < 1:
        raise ValueError("batch size must be at least 1")
    items = list(items)
    return [items[i:i + size] for i in range(0, len(items), size)]


def load_done(path, key="file"):
    """(kept rows, set of done keys) from a jsonl file. rows with an "error" key are dropped, and the file is
    rewritten only when rows were dropped. a missing file gives ([], set())."""
    p = Path(path)
    if not p.exists():
        return [], set()
    kept, dropped = [], 0
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if "error" in row:
            dropped += 1
            continue
        kept.append(row)
    if dropped:
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text("".join(json.dumps(r) + "\n" for r in kept), encoding="utf-8")
        os.replace(tmp, p)
    return kept, {r[key] for r in kept if key in r}


def pending(items, done, is_done=None):
    """the items not yet done, in order. is_done(item) replaces the set check, for example a sidecar file test."""
    if is_done is None:
        return [it for it in items if _key(it) not in done]
    return [it for it in items if not is_done(it)]


def ref_parts(paths, side=512):
    """reference images as message parts, to prepend to every request"""
    from PIL import Image

    from emberfleet.client import img_part, jpeg_b64

    parts = []
    for p in paths:
        with Image.open(p) as im:
            parts.append(img_part(jpeg_b64(im.convert("RGB"), side)))
    return parts


def photo_parts(batch, load, label="PHOTO"):
    """for each item, a text part '<label> <k>' (k from 1) then its image part. load(item) returns a PIL image
    or a base64 jpeg string."""
    from emberfleet.client import img_part, jpeg_b64

    parts = []
    for k, item in enumerate(batch, 1):
        img = load(item)
        b64 = img if isinstance(img, str) else jpeg_b64(img)
        parts.append({"type": "text", "text": f"{label} {k}"})
        parts.append(img_part(b64))
    return parts


def match_rows(batch, rows, key="k"):
    """(item, row) for each row whose key is an int from 1 to len(batch). other rows are dropped."""
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        k = row.get(key)
        if isinstance(k, int) and not isinstance(k, bool) and 1 <= k <= len(batch):
            out.append((batch[k - 1], row))
    return out


def error_rows(batch, exc, name=None, n=120):
    """one {"file": ..., "error": ...} row per item in a failed batch. name(item) gives the file value, and
    defaults to the item's file name. the error text is cut to n characters."""
    text = str(exc)[:n]
    key = name or _key
    return [{"file": key(item), "error": text} for item in batch]


def run_batches(batches, call, *, workers, on_rows):
    """call(batch) for every batch over a thread pool. on_rows(rows) runs in the calling thread, in batch order,
    once per batch, so jsonl writes need no lock. a batch whose call raises becomes error_rows and the pass goes on."""

    def guarded(batch):
        try:
            return list(call(batch) or [])
        except Exception as exc:
            return error_rows(batch, exc)

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for rows in ex.map(guarded, batches):
            on_rows(rows)


def append_jsonl(f, rows):
    """write one json line per row to an open file, then flush"""
    for row in rows:
        f.write(json.dumps(row) + "\n")
    f.flush()
