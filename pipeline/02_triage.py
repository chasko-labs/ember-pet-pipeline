"""stage 2: triage. Ember looks at every photo once and answers: is the pet in it, what else is in it,
is the frame usable. the pet's reference photos go first in every request, so Ember can tell the pet from
other animals in the house.

reads photos from --photos (default <data_dir>/library), writes <data_dir>/manifest/triage.jsonl.
resumable: error rows are dropped on start, and files already in the manifest are skipped.

sample first, then fan out:
    python3 pipeline/02_triage.py --config pipeline/pet.json --limit 32
    python3 pipeline/02_triage.py --config pipeline/pet.json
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

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
VIEWS = ["front", "three_quarter", "profile", "back", "top_down", "face_closeup", "tail_closeup", "none"]
POSES = ["sitting", "lying", "standing", "walking", "crouching", "climbing", "other", "none"]

TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "k": {"type": "integer"},
                    "is_pet": {"type": "boolean"},
                    "other_animals": {"type": "integer"},
                    "people": {"type": "boolean"},
                    "view": {"type": "string", "enum": VIEWS},
                    "pose": {"type": "string", "enum": POSES},
                    "full_body": {"type": "boolean"},
                    "occluded": {"type": "boolean"},
                    "gear": {"type": "string", "enum": ["none", "collar", "harness", "other"]},
                    "usable": {"type": "boolean"},
                    "why": {"type": "string"},
                },
                "required": ["k", "is_pet", "other_animals", "people", "usable"],
            },
        }
    },
    "required": ["results"],
}


def triage_prompt(pet, n, n_refs):
    anchors = "\n".join(f"{i}. {a}" for i, a in enumerate(pet.anchors, 1))
    return (
        f"You triage photos for a LoRA dataset of ONE {pet.species}, {pet.name}.\n"
        f"Identity anchors:\n{anchors}\n"
        f"The first {n_refs} images are reference photos of {pet.name}. They are not part of the batch. "
        f"Then come {n} photos, each preceded by a text label 'PHOTO <k>'. "
        "For each photo return one object. Reply with ONLY a JSON object of the form "
        '{"results": [...]} with one object per photo, keyed by k:\n'
        '{"k": int, "is_pet": bool (the pet is clearly in the photo), "other_animals": int (animals that are not the pet), '
        '"people": bool (any person or part of a person), "view": one of ' + "|".join(VIEWS) + ', '
        '"pose": one of ' + "|".join(POSES) + ', "full_body": bool, "occluded": bool, '
        '"gear": "none|collar|harness|other", "usable": bool (sharp enough and the pet is not hidden), '
        '"why": short string}'
    )


def results_of(reply):
    """the schema puts the rows under 'results'. a bare array is accepted too."""
    rows = reply.get("results", []) if isinstance(reply, dict) else reply
    return [r for r in rows if isinstance(r, dict)]


def photo_names(folder):
    return sorted(p.name for p in Path(folder).iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)


def load_photo(path, side):
    return jpeg_b64(Image.open(path).convert("RGB"), side)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True, help="pet config, e.g. pipeline/pet.json")
    ap.add_argument("--photos", help="folder of photos (default <data_dir>/library)")
    ap.add_argument("--limit", type=int, default=0, help="triage only the first N pending photos")
    ap.add_argument("--shard", default="0/1", help="i/n: this process keeps every n-th photo")
    ap.add_argument("--batch", type=int, help="photos per request (default from config)")
    ap.add_argument("--workers", type=int, help="parallel requests (default from config)")
    a = ap.parse_args(argv)

    cfg = json.loads(Path(a.config).read_text())
    pet = PetScorecard.from_json(a.config)
    side = cfg.get("image_side", 512)
    data_dir = Path(cfg.get("data_dir", "data"))
    photos = Path(a.photos) if a.photos else data_dir / "library"
    out = data_dir / "manifest" / "triage.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)

    _, done = load_done(out) if out.exists() else ([], set())
    names = shard_items(photo_names(photos), a.shard)
    todo = pending(names, done)[: a.limit or None]
    batches = make_batches(todo, a.batch or cfg.get("batch", 8))
    refs = ref_parts(pet.reference_images, side)
    client = EmberClient(effort=cfg.get("effort", "minimal"), stage="triage")

    def call(batch):
        prompt = {"type": "text", "text": triage_prompt(pet, len(batch), len(refs))}
        parts = [prompt] + refs + photo_parts(batch, lambda f: load_photo(photos / f, side))
        reply = client.ember_json(parts, list(batch), schema=TRIAGE_SCHEMA, cache_key=f"{pet.name}-triage")
        return [dict(row, file=item) for item, row in match_rows(batch, results_of(reply))]

    print(f"triage: {len(todo)} pending of {len(names)} photos in {len(batches)} requests", flush=True)
    with out.open("a") as f:
        run_batches(batches, call, workers=a.workers or cfg.get("workers", 8),
                    on_rows=lambda rows: append_jsonl(f, rows))
    print(f"triage: wrote {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
