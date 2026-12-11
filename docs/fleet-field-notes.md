# ember fleet field notes

metered rows from runs in this repo and the cookbook reference. every row names its source.

| date               | setup                                                          | result                                                                                        | source                                  |
| ------------------ | -------------------------------------------------------------- | --------------------------------------------------------------------------------------------- | --------------------------------------- |
| cookbook reference | 10k photos, 8 per request, 512 px, minimal effort, capacity 17 | 24 main-agent calls, 34 subagent-turn calls, 1,251 photo requests, 87 percent album agreement | cookbook organize-photos-with-subagents |
| cookbook baseline  | same library without the settings                              | 11,477 requests, 4.99m output tokens                                                          | cookbook organize-photos-with-subagents |
| cookbook settings  | 8 photos, 512 px, minimal effort                               | 1,251 requests, 0.67m output tokens                                                           | cookbook organize-photos-with-subagents |
| buddy loop         | 1,001 source files, 969 working images, 572 training photos    | 1,516 traced ember calls in the entry, about $2.25 pipeline spend                             | muse-ember-buddy-loop entry             |
| rate sizing        | 16 workers vs 60 req/min team limit                            | http 429 on 238 of 742 photos at 16 workers; 8 workers with backoff and 8 retries lost none   | docs/PATTERN.md sizing rule             |

rule: start at 8 workers and size from live `x-ratelimit-remaining` headers on the first run.
