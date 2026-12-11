# ember-pet-pipeline

decision: use this repo when you need repeatable visual judgment over a
photo library (triage, scoring, captions, checkpoint judging) with
every judgment kept in a trace you can check. muse ember is api-only:
no open weights exist, so this repo drives and documents the hosted
api, and every cost or quality number here is either traced to a run
or marked owed or null. do not use it to study or self-host ember
weights; there are none to fetch.

Contributor rules and the command list: [CONTRIBUTING.md](CONTRIBUTING.md).

train a LoRA on your pet's photos with a fleet of Muse Ember judges.

one cat went through this pipeline: 1001 camera-roll files became 572 training photos and two LoRAs that draw the same cat every time. Ember did the repeated looking: it triaged every photo, boxed every other animal and person, scored every crop, read every image for stray text, wrote every caption, and judged every training checkpoint. this repo is the reusable core of that work, with the pet-specific parts turned into config.

the pattern is Meta's [Muse Ember photo-library cookbook](https://dev.meta.ai/docs/cookbook/muse-ember): plan once, then fan out Ember over shards of images, 8 photos per request at 512 px, and keep every judgment in a trace you can check.

## the shape

```mermaid
flowchart LR
  A[camera roll] --> B[ingest<br/>working images]
  B --> C[triage fleet<br/>is it your pet?<br/>boxes for others]
  C --> D[treat<br/>crop others out]
  D --> E[score fleet<br/>identity anchors]
  E --> F[dataset gates<br/>deterministic]
  F --> G[caption fleet<br/>+ text scan]
  G --> H[train LoRA]
  H --> I[judge fleet<br/>every epoch]
```

three ideas carry it:

- **the fleet is a map, not a chat.** each worker gets a shard, a prompt, and a JSON schema. results come back in order, one row per image, and a failed batch becomes error rows you can retry instead of a lost run.
- **judgment is separate from gates.** Ember scores; plain python decides. the gates are deterministic, testable, and never call a model.
- **every call is traced.** one json line per attempt, written and fsynced before the call returns. a stage cannot finish without its trace, and `check_trace` joins the trace to the manifest by file name.

## quickstart

```bash
git clone https://github.com/chasko-labs/ember-pet-pipeline.git
cd ember-pet-pipeline
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest tests/ -q          # offline, uses a fake Ember server
```

to run the pipeline on your own photos you need a Meta Model API key:

```bash
export MODEL_API_BASE=https://api.meta.ai/v1
export MODEL_API_KEY=...            # never commit this
export EMBER_MODEL=muse-ember-1.0
export RUN_ID=run-1
cp pipeline/pet.example.json pipeline/pet.json   # then edit: name, anchors, references
.venv/bin/python pipeline/02_triage.py --config pipeline/pet.json --limit 32   # sample first
.venv/bin/python pipeline/02_triage.py --config pipeline/pet.json              # then fan out
.venv/bin/python pipeline/03_score.py --config pipeline/pet.json
.venv/bin/python pipeline/04_caption.py --config pipeline/pet.json
.venv/bin/python pipeline/05_dataset_gate.py --config pipeline/pet.json
.venv/bin/python scripts/check_ledger.py trace/sample.jsonl
```

`--limit 32` is the cookbook's first step: read 32 answers before you spend the whole library.

## what is here

| path                      | what it is                                                                                                                   |
| ------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `emberfleet/client.py`    | stdlib Ember client: retries with backoff, cost from usage, bearer redaction, json-schema output, one trace line per attempt |
| `emberfleet/fleet.py`     | sharding, batching, resume from jsonl, reference images, k-index validation, ordered thread-pool runner                      |
| `emberfleet/trace.py`     | trace summary and the manifest join that proves every judged row has a successful call                                       |
| `emberfleet/gates.py`     | the publish gate: host paths, account-shaped digits, key shapes, camera-roll names, plus a private denylist file             |
| `emberfleet/scorecard.py` | a pet identity scorecard: anchors become the judging prompt and the json schema                                              |
| `pipeline/`               | the four stages, driven by `pet.json`: triage, score, caption, dataset gate                                                  |
| `examples/video_fleet/`   | a second fleet shape: 13 workers review 404 candidates, 3 audit rounds, a box fleet for cropping                             |
| `docs/`                   | the pattern, the scorecard template, the trace schema, and what broke                                                        |
| `trace/sample.jsonl`      | a synthetic trace so the gate and the report run offline                                                                     |

## the case study

the full cat-specific repo is public at [chasko-labs/muse-ember-buddy-loop](https://github.com/chasko-labs/muse-ember-buddy-loop). the numbers that matter for a fleet:

| item                            |                                      value |
| ------------------------------- | -----------------------------------------: |
| source files                    |                                       1001 |
| working images after ingest     |                                        969 |
| training photos after gates     |                                        572 |
| traced Ember calls in the entry |                                      1,516 |
| pipeline spend                  |                                about $2.25 |
| video selection fleet           | 13 workers, 404 candidates, 3 audit rounds |

8 workers with backoff is the setting that held. 16 workers met HTTP 429 on 238 of 742 photos; 8 workers saw 130 retries over 490 calls and lost nothing. the trace records the rate-limit headers on every call, so the next run can size itself from evidence.

## privacy

original photos never leave the machine that holds them, and they are never committed. the trace stores prompts, replies, and file names, not images; publish a canonical ledger with names replaced by stable ids, and run `scripts/check_ledger.py` before you push. the gate also reads `LEAK_DENYLIST_FILE`, one regular expression per line, for names that are private to you. keep that file outside the repo.

## checks before a push

there is no hosted ci. the gate is `scripts/hooks/pre-push`: the unit tests, then the publish gate on the sample trace. run it per command, without changing the shared git config:

```bash
git -c core.hooksPath=scripts/hooks push
```

## license

mit. see [LICENSE](LICENSE).
