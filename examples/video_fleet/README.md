# video fleet: from a photo library to generated images, in one short video

a second fleet shape. the pipeline in `pipeline/` judges every photo of one subject. this example judges a
candidate pool of images that mix photos, cutouts and generated art, and picks the frames for a 60 second
vertical video.

the subject in the example is the fictional pet from `pipeline/pet.example.json`. the chapter names are
generic: `library`, `cutouts`, `training`, `renders`, `generated`.

## how it was made

1. build a candidate pool, one json list of `{"id", "path", "chapter"}`. the pool builder is not in this repo.
   a pool of about 400 images in five chapters was the size used for the original run.
2. `review_fleet.py review`: 13 workers run in parallel, one per shard. the pool is split with `shard_items`,
   so every shard mixes chapters. each worker tags look and concept, scores subject match, quality and story
   from 0 to 5, and shortlists 4 distinct images.
3. art direction: pick 30 frames from the shortlists. write what the picks show and what is missing into a
   scorecard file.
4. `review_fleet.py audit`: three workers check the set against the scorecard, in two halves and one
   interleaved mix. each returns duplicate concepts, weak frames, missing looks and a verdict. two rounds
   of this found a duplicate pair and six weak picks, and those frames were replaced. a third round
   reported only one close-up pair, which was replaced.
5. `review_fleet.py bbox`: one worker per 10 images returns the subject's box, so each frame can be cropped
   to 9:16 around the subject.
6. `make_video.sh`: each frame becomes a slow push-in clip. neighbouring clips dissolve over 0.4 s, and the
   result is trimmed to exactly 60.0 s.

the review and audit loops are the fleet pattern from `docs/PATTERN.md`: a plan of shards, one request per
shard, results keyed by the `k` label, and error rows for any batch that fails.

## run it

```bash
export MODEL_API_BASE=https://api.meta.ai/v1
export MODEL_API_KEY=...            # never commit this
export RUN_ID=video-1

python3 examples/video_fleet/review_fleet.py review work/video/pool.json work/video/review \
    --workers 13 --subject "a tabby cat"
python3 examples/video_fleet/review_fleet.py audit work/video/pool.json work/video/selection.json \
    work/video/scorecard.md v1 work/video/audit
python3 examples/video_fleet/review_fleet.py bbox work/video/pool.json work/video/selection.json work/video/bbox
examples/video_fleet/make_video.sh
```

`make_video.sh` reads `work/video/vertical/*.jpg` by default. Those frames must already be 9:16. Set
`FRAMES_DIR`, `OUT` and `DURATION` to change the input, the output or the length.

## the frame table

The original run kept a table of its 30 frames: one row each with the frame id, chapter, look, concept, and
three scores (subject match, quality, story). The table is a result of one run, so it is not copied here.
Fill in your own after the audit rounds.

## what this example does not do

- it does not build the candidate pool.
- it does not crop frames to 9:16. the bbox output is the input for that crop.
- it does not key out a cutout background.

## the open problem

the audit kept flagging a few generated frames for identity drift: the subject's coat read wrong. those frames
stayed in the video on purpose, as the honest middle of the story. the audit reports drift, and the
person making the video decides whether the drift is the point.
