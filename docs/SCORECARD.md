# the pet scorecard

a scorecard is the rubric Ember applies to every crop, checkpoint sample, and render. it is the one file you rewrite for your pet. `pipeline/pet.example.json` holds it as data; `emberfleet/scorecard.py` turns it into a prompt and a json schema.

## write anchors a camera can see

an anchor is a marking or proportion that is visible in a photo and stable across poses. write seven, in this order:

1. face blaze and muzzle
2. nose and eyes, including that both eyes are the same color
3. head markings
4. back and flank markings, and where they stop
5. chest, belly, legs, and paws
6. tail: color, rings, tip, length
7. coat, body proportion, ears, and age

the cat example in `pet.example.json` is a white cat with a dark tabby cap and saddle. a dog example would anchor ear set, mask, chest patch, feathering, tail carriage, coat, and proportion. the point is not the species. the point is that every anchor is checkable in one glance.

## visible is a separate question from correct

for each photo, Ember lists which anchors are clearly visible and match. an anchor hidden by a collar, a crop, or a shadow is not a fail and not a pass. it is missing evidence. the score stage records `visible`, and the dataset gate decides how much missing evidence it will accept.

## anatomy, lettering, and gear are separate checks

identity anchors do not catch a twisted body or a painted word. run three more checks on every image that matters:

- anatomy: one animal, one tail of natural length attached at the base of the spine, four legs, no fused or doubled limbs
- coat and age: the right colors, an adult and not a baby
- lettering and gear: no text, no logos, no collar, harness, or clothing that hides markings

the anatomy check is worth a second call on a close-up crop. full-frame scores missed body warp that the crop caught.

## disputes are data

the cat's eye color is disputed: the owner says amber, the reference photos and the brand file say pale yellow-green. the scorecard records the dispute and does not settle it by guessing. measure the reference, write down both values, and let the owner decide.

## the schema

`PetScorecard.schema()` returns a json schema for the score reply:

```json
{
  "type": "object",
  "properties": {
    "results": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "k": { "type": "integer" },
          "visible": { "type": "array", "items": { "type": "integer" } },
          "is_pet": { "type": "boolean" },
          "exposure": { "type": "string", "enum": ["good", "dark", "blown"] },
          "sharp": { "type": "boolean" },
          "framing": { "type": "string" },
          "pose": { "type": "string" },
          "quality": { "type": "integer" },
          "note": { "type": "string" }
        },
        "required": ["k", "visible", "is_pet", "quality"]
      }
    }
  },
  "required": ["results"]
}
```
