# run logs

start with the [readme](../README.md). these files are evidence for measured figures, not a tutorial.

## what is here

per-attempt trace rows live in `trace/`: one json line per ember attempt, written and fsynced before the call returns. `scripts/check_ledger.py` gates a trace file, and the manifest join proves every judged row has a successful call. `trace/sample.jsonl` is a synthetic trace so the gate runs offline.

fleet runs resume from the jsonl manifest: failed batches become error rows and the pass continues. deterministic python gates stay separate from ember scores.

## rules

1. redact when writing: keys and bearer tokens never land in a trace row.
2. unknown is null, never zero.
3. keep every row: blocked and failed rows are the most useful ones.
4. one change per run: sample 32, freeze the scorecard and manifest, then fan out.
