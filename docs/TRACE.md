# the trace

every call to Ember is one json object per line in `trace/ember_calls.jsonl`, written and fsynced before the call returns. the raw file holds your file names, so it is not committed. the publishable form replaces names with stable ids and is checked by `scripts/check_ledger.py`.

## record schema

| field                 | meaning                                                                                              |
| --------------------- | ---------------------------------------------------------------------------------------------------- |
| `ts`                  | utc time                                                                                             |
| `run`                 | run id from `RUN_ID`                                                                                 |
| `stage`               | the script that made the call                                                                        |
| `model`               | model id the api reported                                                                            |
| `params`              | request settings besides messages: `reasoning_effort`, `response_format`, `prompt_cache_key`, `seed` |
| `usage`               | the api usage block, including cached and reasoning token details                                    |
| `cost_usd`            | the call priced from `usage` at the client's price table                                             |
| `limits`              | `x-ratelimit-remaining-requests` and `-tokens` after the call                                        |
| `id`, `finish_reason` | response id and why generation stopped                                                               |
| `secs`                | wall-clock latency of the successful attempt                                                         |
| `retries`             | failed attempts before it                                                                            |
| `images`              | images in the request, including reference images                                                    |
| `files`               | the file behind each label, in order                                                                 |
| `prompt`              | the instruction text, in full                                                                        |
| `labels`              | the per-image labels                                                                                 |
| `reply`               | the reply text, in full                                                                              |
| `error`               | on failed attempts only, with `usage` null                                                           |

images are counted and named, never stored in the trace.

## the checks

```bash
python3 scripts/check_ledger.py trace/sample.jsonl   # no host paths, account-shaped digits, key shapes, camera names
python3 -c "from emberfleet.trace import summarize; print(summarize('trace/sample.jsonl'))"
```

`check_trace(trace_path, manifest_path, run, stage)` is the join: every manifest row needs a successful call in that run that names its file, and no successful call may lack a file list. error rows in the manifest fail the stage. a stage cannot finish without its trace.

## publish a canonical ledger

1. replace every camera-roll name with a stable id (`photo-0001`), keeping suffixes so a restyle stays linked to its original. keep the map private.
2. run every line through the client's `redact`.
3. run `check_ledger` with `LEAK_DENYLIST_FILE` pointing at your private names.
4. scan the whole tree, not only the ledger, before the repo goes public.
