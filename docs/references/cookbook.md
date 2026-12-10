# cookbook: organize photos with subagents

- index: https://dev.meta.ai/docs/cookbook/muse-ember
- recipe: https://dev.meta.ai/docs/cookbook/organize-photos-with-subagents
- source: meta-models/meta-model-cookbook `08_muse_ember/02_organizing_images_with_subagents`, model muse-ember-1.1, harness muse code cli.

## fleet pattern

one prompt in muse code. the main agent (ember) samples 32 photos, picks albums, sends one 8-photo test request, writes a workspace `pipeline.py`, splits photos into 16 shards, and spawns 16 ember subagents in one step, each running the pipeline on its shard. the main agent renames and moves into albums and verifies every photo is filed.

## settings that matter

8 photos per request, 512 px images, minimal reasoning effort for photo requests. main agent high effort, workers low effort, 20-turn limit. `agents.execution_capacity=17`, `workflow_trigger_mode` off, provider retry 2 to 4 seconds, parallel tool calls, yolo mode. without these settings an earlier run cost 11,477 requests and 4.99m output tokens vs 1,251 requests and 0.67m output tokens.

## what this repo keeps from the recipe

plan once then fan out. sample 32 before the full run. one request, one json schema keyed by k. reference images first in every request as a cacheable prefix. resume from the jsonl manifest, not memory. judgment separate from deterministic python gates. every attempt traced, with `check_trace` joining trace to manifest by file name.
