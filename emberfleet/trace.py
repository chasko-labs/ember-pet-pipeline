"""trace summary and the manifest join: proves every judged row has a successful call that names its file.

a trace is jsonl, one line per Ember attempt, written by emberfleet.client. a line with an `error` key is a failed attempt.
"""
import json
from pathlib import Path


def _records(trace_path):
    p = Path(trace_path)
    if not p.exists():
        return []
    out = []
    with open(p) as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def _in_run(rec, run):
    return run is None or rec.get("run") == run


def summarize(trace_path, run=None):
    """{'calls': int, 'failed': int, 'input_tokens': int, 'cached_tokens': int,
       'output_tokens': int, 'cost_usd': float} for the run, or all runs.
    calls counts every attempt, failed counts the attempts that errored, and token and cost sums come from
    successful attempts only."""
    out = dict(calls=0, failed=0, input_tokens=0, cached_tokens=0, output_tokens=0, cost_usd=0.0)
    for rec in _records(trace_path):
        if not _in_run(rec, run):
            continue
        out["calls"] += 1
        if "error" in rec:
            out["failed"] += 1
            continue
        u = rec.get("usage") or {}
        out["input_tokens"] += u.get("prompt_tokens", 0) or 0
        out["cached_tokens"] += (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
        out["output_tokens"] += u.get("completion_tokens", 0) or 0
        out["cost_usd"] += rec.get("cost_usd", 0) or 0
    out["cost_usd"] = round(out["cost_usd"], 6)
    return out


def check_trace(trace_path, manifest_path, run, stage):
    """print one line; True when every manifest row has a successful call naming its file
    and no manifest row is an error row. also False when a successful call has no file list"""
    recs = _records(trace_path)
    ok_calls = [r for r in recs if r.get("run") == run and "error" not in r]
    nofiles = sum(1 for c in ok_calls if not c.get("files"))
    stage_calls = [c for c in ok_calls if c.get("stage") == stage]
    traced = {f for c in stage_calls for f in (c.get("files") or [])}

    man = Path(manifest_path)
    if not man.exists():
        print(f"{stage:22} FAIL manifest missing")
        return False
    rows = [json.loads(line) for line in open(man) if line.strip()]
    errors = sum(1 for r in rows if "error" in r)
    untraced = sum(1 for r in rows if r.get("file") not in traced)
    ok = errors == 0 and untraced == 0 and nofiles == 0
    print(f"{stage:22} rows {len(rows):5}  traced by name {len(rows) - untraced:5}  error rows {errors:3}  "
          f"calls {len(stage_calls):4}  no file list {nofiles:3}  {'ok' if ok else 'FAIL'}")
    return ok
