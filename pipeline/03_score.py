"""stage 3: score. Ember rates every photo that triage kept as the pet, against the pet's identity anchors.
it records which anchors are visible and match, exposure, sharpness, and an overall quality from 1 to 5.
the reference photos go first in every request. the scoring is judgment only. 06 gates decide what trains.

reads triage rows with is_pet and usable set, writes <data_dir>/manifest/score.jsonl.
resumable: error rows are dropped on start, and files already scored are skipped.

usage: python3 pipeline/03_score.py --config pipeline/pet.json [--limit N]
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from emberfleet.client import EmberClient, jpeg_b64  # noqa: E402
from emberfleet.fleet import (  # noqa: E402
    append_jsonl,
    load_done,
    make_batches,
    match_rows,
    pending,
    photo_parts,
    ref_parts,
    run_batches,
    shard_items,
)
from emberfleet.scorecard import PetScorecard  # noqa: E402


def results_of(reply):
    rows = reply.get("results", []) if isinstance(reply, dict) else reply
    return [r for r in rows if isinstance(r, dict)]


def load_photo(path, side):
    return jpeg_b64(Image.open(path).convert("RGB"), side)


def read_rows(path):
    """manifest rows as a list, error rows dropped. missing file is an empty list."""
    if not Path(path).exists():
        return []
    rows = [json.loads(line) for line in open(path) if line.strip()]
    return [r for r in rows if "error" not in r]


def candidates(triage_rows):
    """triage rows the pet is in, with a usable frame. one row per file."""
    seen = {}
    for r in triage_rows:
        if r.get("is_pet") is True and r.get("usable") is True:
            seen[r["file"]] = r
    return sorted(seen)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True, help="pet config, e.g. pipeline/pet.json")
    ap.add_argument("--photos", help="folder the triage photos came from (default <data_dir>/library)")
    ap.add_argument("--limit", type=int, default=0, help="score only the first N pending photos")
    ap.add_argument("--shard", default="0/1", help="i/n: this process keeps every n-th photo")
    ap.add_argument("--batch", type=int, help="photos per request (default from config)")
    ap.add_argument("--workers", type=int, help="parallel requests (default from config)")
    a = ap.parse_args(argv)

    cfg = json.loads(Path(a.config).read_text())
    pet = PetScorecard.from_json(a.config)
    side = cfg.get("image_side", 512)
    data_dir = Path(cfg.get("data_dir", "data"))
    photos = Path(a.photos) if a.photos else data_dir / "library"
    triage = data_dir / "manifest" / "triage.jsonl"
    out = data_dir / "manifest" / "score.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)

    _, done = load_done(out) if out.exists() else ([], set())
    names = shard_items(candidates(read_rows(triage)), a.shard)
    todo = pending(names, done)[: a.limit or None]
    batches = make_batches(todo, a.batch or cfg.get("batch", 8))
    refs = ref_parts(pet.reference_images, side)
    client = EmberClient(effort=cfg.get("effort", "minimal"), stage="score")
    schema = pet.schema()

    def call(batch):
        prompt = {"type": "text", "text": pet.prompt(len(batch))}
        parts = [prompt] + refs + photo_parts(batch, lambda f: load_photo(photos / f, side))
        reply = client.ember_json(parts, list(batch), schema=schema, cache_key=f"{pet.name}-score")
        return [dict(row, file=item) for item, row in match_rows(batch, results_of(reply))]

    print(f"score: {len(todo)} pending of {len(names)} triaged photos in {len(batches)} requests", flush=True)
    with out.open("a") as f:
        run_batches(batches, call, workers=a.workers or cfg.get("workers", 8),
                    on_rows=lambda rows: append_jsonl(f, rows))
    print(f"score: wrote {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
