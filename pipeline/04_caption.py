"""stage 4: caption. Ember writes the variable tags for each photo: framing, pose, view, setting, and any
gear the pet wears. it also flags visible text or logos, which the dataset gate reads.

the identity part of each caption is not Ember's job. it is the trigger word plus the pet's anchors,
written from the config, so the identity stays on one stable token. Ember never describes coat colour,
markings, eyes or tail.

reads triage rows with is_pet and usable set, writes <data_dir>/manifest/caption.jsonl.
resumable: error rows are dropped on start, and files already captioned are skipped.

usage: python3 pipeline/04_caption.py --config pipeline/pet.json [--limit N]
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
    run_batches,
    shard_items,
)
from emberfleet.scorecard import PetScorecard  # noqa: E402

CAPTION_SCHEMA = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "k": {"type": "integer"},
                    "tags": {"type": "string"},
                    "has_text": {"type": "boolean"},
                },
                "required": ["k", "tags", "has_text"],
            },
        }
    },
    "required": ["results"],
}

PROMPT = (
    "Write LoRA training tags for {n} photos of the same animal, each preceded by 'PHOTO <k>'. "
    "Tags, in this order:\n"
    "1. framing, one of: full body, upper body, face close-up, partial view\n"
    "2. one pose tag, one of: sitting, standing, walking, lying, loaf, curled up, crouching\n"
    "3. camera view and what the animal is doing\n"
    "4. any gear the animal wears, named with its colour, for example: blue collar, leash. "
    "If it wears nothing, write: no gear\n"
    "5. setting, background, lighting, props\n"
    "Do NOT describe the animal's fur, colours, markings, eyes, nose, tail or breed. "
    "6 to 12 short comma tags, lowercase. Set has_text to true when any text, logo or lettering is visible.\n"
    'Reply ONLY a JSON object of the form {"results": [{"k": int, "tags": "comma, separated", "has_text": bool}]}.'
)


def results_of(reply):
    rows = reply.get("results", []) if isinstance(reply, dict) else reply
    return [r for r in rows if isinstance(r, dict)]


def read_rows(path):
    if not Path(path).exists():
        return []
    rows = [json.loads(line) for line in open(path) if line.strip()]
    return [r for r in rows if "error" not in r]


def candidates(triage_rows):
    seen = {}
    for r in triage_rows:
        if r.get("is_pet") is True and r.get("usable") is True:
            seen[r["file"]] = r
    return sorted(seen)


def trigger_word(pet):
    """one stable token for the pet, for example mochi_cat. the trigger is the identity handle."""
    return f"{pet.name.lower().replace(' ', '_')}_{pet.species.lower().replace(' ', '_')}"


def caption_text(pet, tags):
    identity = ", ".join([trigger_word(pet)] + list(pet.anchors))
    return f"{identity}, photo, {tags.strip().strip(',').strip()}"


def load_photo(path, side):
    return jpeg_b64(Image.open(path).convert("RGB"), side)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True, help="pet config, e.g. pipeline/pet.json")
    ap.add_argument("--photos", help="folder the triage photos came from (default <data_dir>/library)")
    ap.add_argument("--limit", type=int, default=0, help="caption only the first N pending photos")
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
    out = data_dir / "manifest" / "caption.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)

    _, done = load_done(out) if out.exists() else ([], set())
    names = shard_items(candidates(read_rows(triage)), a.shard)
    todo = pending(names, done)[: a.limit or None]
    batches = make_batches(todo, a.batch or cfg.get("batch", 8))
    client = EmberClient(effort=cfg.get("effort", "minimal"), stage="caption")

    def call(batch):
        prompt = {"type": "text", "text": PROMPT.format(n=len(batch))}
        parts = [prompt] + photo_parts(batch, lambda f: load_photo(photos / f, side))
        reply = client.ember_json(parts, list(batch), schema=CAPTION_SCHEMA, cache_key=f"{pet.name}-caption")
        matched = match_rows(batch, results_of(reply))
        return [
            {"file": item, "caption": caption_text(pet, row["tags"]), "has_text": bool(row.get("has_text"))}
            for item, row in matched
        ]

    print(f"caption: {len(todo)} pending of {len(names)} triaged photos in {len(batches)} requests", flush=True)
    with out.open("a") as f:
        run_batches(batches, call, workers=a.workers or cfg.get("workers", 8),
                    on_rows=lambda rows: append_jsonl(f, rows))
    print(f"caption: wrote {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
