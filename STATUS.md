# status

## 2026-12-10 ergo-shape docs pass

- added `STATUS.md`, `evals/tasks.json`, `bin/check` plus `.githooks/pre-push`, `docs/references/`, `docs/fleet-field-notes.md`, and `runs/README.md` to match the [ergo](https://github.com/BryanChasko/ergo) standard.
- private tooling is unchanged: `emberfleet/` client and fleet, `pipeline/` stages, `scripts/check_ledger.py`, `trace/` per-attempt rows.
- owed: re-read of the meta pricing page for ember 1.1 vs 1.0 per-token rates and the 1.0 long-context over-200k billing line before publishing totals; live 1,752-picture buddy-loop spend row not re-executed here.

## 2026-12-10 fleet heuristics in use

- 8 photos per request at 512 px jpeg q85, `reasoning_effort` minimal, stable `prompt_cache_key` prefix, json-schema constrained decode, max 50 images per request.
- 8 retries with exponential backoff; permanent failure on 4xx except 408, 409, 429; every attempt traced with stage, model, usage, cost, seconds, limits, id, finish reason.
- `redact()` scrubs keys and bearer tokens; `parse_json` repairs missing-comma arrays then k-index checks; `ember_json` asks once more on failure.
- sizing: 16 workers hit http 429 against a 60 req/min team limit; 8 workers with backoff and 8 retries lost none. start at 8 and size from `x-ratelimit` headers in trace.
