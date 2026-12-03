"""video fleet: Ember workers review a candidate pool for a short vertical video.

modes:
  review  one worker per shard. each worker judges look, concept, subject match, quality and story for
          every image in its shard, then shortlists 4 distinct images. out: <out>/shardNN.json
  audit   the current selection goes to three workers (two halves and one interleaved mix). each returns
          duplicate concepts, weak frames, missing looks and a verdict. out: <out>/audit-<tag>.json
  bbox    one worker per 10 images returns the subject's box in 0-1 coordinates, so a 9:16 crop can
          centre on it. out: <out>/bbox.json

the pool is a json list of {"id": str, "path": str, "chapter": str}. paths are relative to the working
directory. the key comes from MODEL_API_KEY, and the client reads it from the environment.

usage:
  python3 examples/video_fleet/review_fleet.py review pool.json out/ --workers 13 --subject "a tabby cat"
  python3 examples/video_fleet/review_fleet.py audit pool.json selection.json scorecard.md v1 out/
  python3 examples/video_fleet/review_fleet.py bbox pool.json selection.json out/
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from emberfleet.client import EmberClient, jpeg_b64  # noqa: E402
from emberfleet.fleet import (  # noqa: E402
    match_rows,
    photo_parts,
    run_batches,
    shard_items,
)

REVIEW = """You are an art director for a short vertical video. The video moves from the photo library of {subject}
to AI-generated images of the same subject. Below are {n} candidate images, each preceded by a label 'PHOTO <k>'.
For every image return one object:
{{"k": int,
 "look": one of "photo","cutout","ai-photoreal","ai-painted","ai-drawn","ai-3d","ai-collage","other",
 "concept": 6-12 words: subject, pose, setting and style as one distinctive phrase,
 "subject_match": 0-5 (is it clearly {subject}, and only one animal or person),
 "quality": 0-5 (sharp, well composed, no artifacts, no text, no gear that hides the subject),
 "story": 0-5 (how well it works as a beat in a photo-to-AI story),
 "flaw": short string or ""}}
Then pick the 4 best DISTINCT images (different concept, pose, setting or style; not near-duplicates) as
"shortlist": [k, ...].
Reply with ONLY JSON: {{"images": [...], "shortlist": [...]}}"""

AUDIT = """You are an art director auditing a set of {n} images for a short vertical video about {subject}.
Scorecard from a human review of a few picks:
{scorecard}
Each image is preceded by a label 'PHOTO <k>'. Judge DIVERSITY: two images are the same concept if subject,
pose, setting and style all read alike. A different style (photo, drawing, 3D, painting) counts as a different
concept even in the same place.
Return ONLY JSON: {{"duplicates": [[k, k], ...] (pairs that read as the same concept),
"weak": [{{"k": int, "why": str}}] (wrong subject, artifacts, text, off-story),
"missing_looks": [str] (looks or settings the set lacks), "verdict": "pass" or "revise"}}"""

BBOX = (
    "For each image give the subject's tight bounding box as [x0,y0,x1,y1] in 0-1 image coordinates, "
    "tail included if shown. Each image is preceded by a label 'PHOTO <k>'. "
    'Reply ONLY JSON: {"boxes": [{"k": int, "box": [x0,y0,x1,y1]}]}'
)


def load_pool(path):
    return {p["id"]: p for p in json.loads(Path(path).read_text())}


def image_loader(pool, side):
    def load(item_id):
        return jpeg_b64(Image.open(pool[item_id]["path"]).convert("RGB"), side)

    return load


def results_list(reply, key):
    return reply.get(key, []) if isinstance(reply, dict) else reply


def review(pool_path, out_dir, workers, subject, side, effort):
    pool = load_pool(pool_path)
    client = EmberClient(effort=effort, stage="review")
    load = image_loader(pool, side)
    shards = [shard_items(list(pool), f"{i}/{workers}") for i in range(workers)]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    def call(batch):
        shard = shards.index(batch)
        prompt = {"type": "text", "text": REVIEW.format(subject=subject, n=len(batch))}
        reply = client.ember_json([prompt] + photo_parts(batch, load), list(batch), effort=effort)
        images = [dict(row, id=item) for item, row in match_rows(batch, results_list(reply, "images"))]
        shortlist = [batch[k - 1] for k in results_list(reply, "shortlist")
                     if isinstance(k, int) and 1 <= k <= len(batch)]
        return [{"shard": shard, "images": images, "shortlist": shortlist}]

    def on_rows(rows):
        for row in rows:
            if "error" in row:
                with (out / "errors.jsonl").open("a") as f:
                    append_jsonl(f, [row])
                continue
            (out / f"shard{row['shard']:02d}.json").write_text(json.dumps(row, indent=1))

    run_batches(shards, call, workers=workers, on_rows=on_rows)
    return out


def audit(pool_path, selection_path, scorecard_path, tag, out_dir, subject, side, effort):
    pool = load_pool(pool_path)
    sel = json.loads(Path(selection_path).read_text())
    card = Path(scorecard_path).read_text()
    client = EmberClient(effort=effort, stage="audit")
    load = image_loader(pool, side)
    batches = [sel[:15], sel[15:], sel[::2]]
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    def call(batch):
        prompt = {"type": "text", "text": AUDIT.format(n=len(batch), subject=subject, scorecard=card)}
        return [client.ember_json([prompt] + photo_parts(batch, load), list(batch), effort=effort)]

    results = []

    def on_rows(rows):
        results.extend(rows)

    run_batches(batches, call, workers=3, on_rows=on_rows)
    (out / f"audit-{tag}.json").write_text(json.dumps(results, indent=1))
    return out / f"audit-{tag}.json"


def bbox(pool_path, selection_path, out_dir, side, effort):
    pool = load_pool(pool_path)
    sel = json.loads(Path(selection_path).read_text())
    client = EmberClient(effort=effort, stage="bbox")
    load = image_loader(pool, side)
    batches = [sel[i:i + 10] for i in range(0, len(sel), 10)]
    boxes = {}

    def call(batch):
        prompt = {"type": "text", "text": BBOX}
        reply = client.ember_json([prompt] + photo_parts(batch, load), list(batch), effort=effort)
        return [{"id": item, "box": row["box"]} for item, row in match_rows(batch, results_list(reply, "boxes"))]

    def on_rows(rows):
        for row in rows:
            if "error" not in row:
                boxes[row["id"]] = row["box"]

    run_batches(batches, call, workers=3, on_rows=on_rows)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "bbox.json").write_text(json.dumps(boxes, indent=1))
    return out / "bbox.json"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["review", "audit", "bbox"])
    ap.add_argument("pool")
    ap.add_argument("rest", nargs="*", help="review: out_dir. audit: selection scorecard tag out_dir. bbox: selection out_dir")
    ap.add_argument("--workers", type=int, default=13, help="review shards, one worker each")
    ap.add_argument("--subject", default="the subject", help="what the images show, in a few words")
    ap.add_argument("--side", type=int, default=448, help="long side in pixels for each image")
    ap.add_argument("--effort", default="low", help="reasoning effort")
    a = ap.parse_args(argv)

    if a.mode == "review":
        if len(a.rest) != 1:
            ap.error("review takes one out_dir")
        review(a.pool, a.rest[0], a.workers, a.subject, a.side, a.effort)
    elif a.mode == "audit":
        if len(a.rest) != 4:
            ap.error("audit takes selection scorecard tag out_dir")
        audit(a.pool, a.rest[0], a.rest[1], a.rest[2], a.rest[3], a.subject, a.side, a.effort)
    else:
        if len(a.rest) != 2:
            ap.error("bbox takes selection out_dir")
        bbox(a.pool, a.rest[0], a.rest[1], a.side, a.effort)
    return 0


if __name__ == "__main__":
    sys.exit(main())
