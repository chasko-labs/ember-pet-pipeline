"""stage 5: dataset gate. plain python decides what trains. this stage calls no model and makes no network call.

the gate reads the triage, score and caption manifests, one decision per triaged photo, and writes
<data_dir>/manifest/gate.jsonl with {"file", "accept", "reasons"}. the file is rewritten on every run,
so the gate is idempotent: change a threshold, run again, and the decisions follow.

rules (all must hold to accept):
  triage   the pet is in frame, the frame is usable, no other animal, no person, and no gear on the pet
  score    the pet is in frame, at least --min-visible anchors are visible, quality is at least
           --min-quality, the photo is sharp, and exposure is good
  caption  a caption exists, and no text or logo is visible
when a gate and a score disagree, the gate wins. a disagreement is a bug in the prompt or the gate.

usage: python3 pipeline/05_dataset_gate.py --config pipeline/pet.json [--min-visible 4] [--min-quality 3]
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def read_rows(path):
    """manifest rows keyed by file. error rows are dropped. a later row for the same file wins."""
    if not Path(path).exists():
        return {}
    out = {}
    with open(path) as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            if "error" not in row:
                out[row["file"]] = row
    return out


def decide(triage, score=None, caption=None, *, min_visible=4, min_quality=3):
    """(accept, reasons). reasons is empty when the photo is accepted. pure function, no I/O."""
    reasons = []
    if triage is None:
        return False, ["no triage row"]

    if triage.get("is_pet") is not True:
        reasons.append("triage: pet not in frame")
    if triage.get("usable") is not True:
        reasons.append("triage: frame not usable")
    if int(triage.get("other_animals") or 0) > 0:
        reasons.append("triage: other animal in frame")
    if triage.get("people") is True:
        reasons.append("triage: person in frame")
    if triage.get("gear", "none") != "none":
        reasons.append("triage: gear on pet")

    if score is None:
        reasons.append("no score row")
    else:
        visible = score.get("visible") or []
        if score.get("is_pet") is not True:
            reasons.append("score: pet not in frame")
        if len(visible) < min_visible:
            reasons.append(f"score: {len(visible)} anchors visible, need {min_visible}")
        if int(score.get("quality") or 0) < min_quality:
            reasons.append(f"score: quality below {min_quality}")
        if score.get("sharp") is False:
            reasons.append("score: not sharp")
        if score.get("exposure", "good") != "good":
            reasons.append(f"score: exposure {score.get('exposure')}")

    if caption is None:
        reasons.append("no caption row")
    elif caption.get("has_text") is True:
        reasons.append("caption: text or logo in frame")

    return (not reasons), reasons


def write_gate(path, decisions):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        for file in sorted(decisions):
            accept, reasons = decisions[file]
            f.write(json.dumps({"file": file, "accept": accept, "reasons": reasons}) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", required=True, help="pet config, e.g. pipeline/pet.json")
    ap.add_argument("--min-visible", type=int, default=4, help="anchors that must be visible")
    ap.add_argument("--min-quality", type=int, default=3, help="score quality, 1 to 5")
    a = ap.parse_args(argv)

    data_dir = Path(json.loads(Path(a.config).read_text()).get("data_dir", "data"))
    manifest = data_dir / "manifest"
    triage = read_rows(manifest / "triage.jsonl")
    score = read_rows(manifest / "score.jsonl")
    caption = read_rows(manifest / "caption.jsonl")

    decisions = {
        file: decide(row, score.get(file), caption.get(file),
                     min_visible=a.min_visible, min_quality=a.min_quality)
        for file, row in triage.items()
    }
    write_gate(manifest / "gate.jsonl", decisions)
    accepted = sum(1 for ok, _ in decisions.values() if ok)
    print(f"gate: accepted {accepted} of {len(decisions)} triaged photos -> {manifest / 'gate.jsonl'}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
