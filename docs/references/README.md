# references

an archive of published sources on muse ember, read before each run. each source has its own entry (url, summary, facts with numbers, conflicts with the readme).

- [official sources](official.md): meta model pages and the open-weight-models page.
- [cookbook](cookbook.md): the meta model cookbook ember recipes, including the photo-fleet pattern this repo reuses.
- builder center posts: community writing, not meta documentation. when a post and a meta page disagree, the meta page wins. when either disagrees with a measured run in `trace/`, the run is reported next to the published figure.

to add a source: append an entry in the same format, then update the findings below if it changes one.

## findings across sources

- ember ships as `muse-ember-1.0` and `muse-ember-1.1`: 1m context, 524k max output, minimal-to-max reasoning effort, text image video audio and pdf in, text out, standard tier only, same request body across spark and wonder.
- the open-weight-models page lists only spark open 816b and glimmer 30b. there is no ember open-weights entry, so no hf repo or published size is cited here.
- the cookbook photo-fleet reference run used 1,251 photo requests for 10k photos at 87 percent album agreement, against 11,477 requests and 4.99m output tokens without the cookbook settings (8 photos, 512 px, minimal effort, capacity 17).
