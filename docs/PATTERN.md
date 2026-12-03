# the fleet pattern

## plan once, then fan out

the unit of work is one judgment about one image: is this the pet, which anchors are visible, what is in the crop, what tags belong on it. one request can carry many images, and many requests can run at once. so the plan is a list of shards, and the fleet is a thread pool over it.

the cookbook's settings are the starting point: 8 photos per request, 512 px on the long side, minimal reasoning for captions and triage. judging that decides a dataset or a LoRA is worth more effort; this project ran those at `high`.

## sample before you fan out

run the first 32 images, read the answers by eye, then run the rest. a wrong prompt is cheap at 32 and expensive at 1000. the sample is also where you learn whether the reference images actually separate your pet from the other animals in the house.

## one request, one schema

every stage asks for a json array with one object per image, keyed by the `k` label sent with the image. a json schema constrains decoding, so the reply parses. the client still validates `1 <= k <= len(batch)` and drops rows that point outside the batch. a dropped row is not done, so the next run asks again.

reference images go first in every request. they are a stable prefix, which the api caches, and they are the difference between "a tabby cat" and "this tabby cat".

## resume is a file, not a memory

each stage appends to a jsonl manifest. on start it reads the manifest, drops error rows, and skips files already done. a killed run costs the batch in flight, not the run. error rows carry the exception text, so a failure is data you can read.

## judgment is not a gate

Ember returns scores. plain python decides what trains:

- identity: which anchors are visible and match
- anatomy: one animal, natural tail, four legs
- age and coat: adult, not a kitten; the right colors
- lettering and gear: no logos, no text, no collar that hides markings
- exposure and sharpness

the gates are deterministic and unit-tested. when a gate and a score disagree, the gate wins, and the disagreement is a bug in the prompt or the gate.

## the trace is the receipt

every attempt, success or failure, is one json line with the stage, model, request settings, usage, cost, latency, rate-limit headroom, the full prompt, the labels, the file names, and the full reply. the line is fsynced before the call returns. a stage that cannot write its trace stops.

`check_trace` joins the trace to the manifest: every judged row needs a successful call that names its file, and no successful call may lack a file list. that is how a fleet of a thousand calls stays auditable.

## sizing the fleet

read `x-ratelimit-remaining-requests` from the trace. the docs said 3,000 requests a minute; the team got 60. 16 workers lost 238 of 742 photos to HTTP 429 in one run. 8 workers with exponential backoff, 8 retries, and a 60 s cap lost none. start at 8, then let the headers argue.
