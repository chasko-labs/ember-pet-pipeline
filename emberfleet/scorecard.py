"""the pet scorecard: the rubric Ember applies to each image, as a prompt and a json schema.

the prompt and the schema describe one reply shape: {"results": [one object per image]}. every field name, enum and
bound in the schema is also stated in the prompt. tests/test_scorecard.py holds them to that.
the field list and its meaning are in docs/SCORECARD.md.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

EXPOSURE = ["good", "dark", "blown"]
QUALITY_MIN, QUALITY_MAX = 1, 5


@dataclass
class PetScorecard:
    name: str
    species: str
    anchors: list[str]
    reference_images: list[str] = field(default_factory=list)

    @classmethod
    def from_json(cls, path):
        """read a scorecard file. the fields may sit under a top-level "pet" key, as in pipeline/pet.example.json.
        "references" is accepted for "reference_images"."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        pet = data.get("pet", data) if isinstance(data, dict) else None
        if not isinstance(pet, dict):
            raise ValueError("scorecard must be a json object")
        for key in ("name", "species", "anchors"):
            if key not in pet:
                raise ValueError(f"scorecard is missing {key!r}")
        anchors = pet["anchors"]
        if not isinstance(anchors, list) or not anchors or not all(isinstance(a, str) and a.strip() for a in anchors):
            raise ValueError("anchors must be a non-empty list of strings")
        refs = pet.get("reference_images", pet.get("references", []))
        return cls(name=str(pet["name"]), species=str(pet["species"]), anchors=list(anchors),
                   reference_images=list(refs))

    def prompt(self, n, label="PHOTO"):
        """the instruction for a batch of n images. image k is preceded by the text '<label> k'."""
        if not isinstance(n, int) or n < 1:
            raise ValueError("n must be a positive integer")
        top = len(self.anchors)
        anchors = "\n".join(f"{i}. {a}" for i, a in enumerate(self.anchors, 1))
        return (
            f"You judge photos for a LoRA training set of ONE {self.species}, {self.name}.\n"
            f"Identity anchors, numbered 1 to {top}:\n{anchors}\n\n"
            f"The images follow, each preceded by the text label '{label} <k>', numbered 1 to {n}. "
            f"Reference photos of the same animal may come first. They are not among the {n} images.\n\n"
            "For each image, list the anchor numbers that are clearly visible and match. An anchor hidden by "
            "gear, angle, crop, or shadow is not visible, and it is not a fail either. Also judge anatomy (one "
            "animal, four legs, one tail of natural length) and lettering or gear (no text, logos, collar or "
            "harness that hides a marking).\n\n"
            f"Reply with ONLY a JSON object of the form {{\"results\": [...]}} holding exactly {n} objects, one per "
            "image, in label order. Each object has these fields:\n"
            f"- \"k\": integer, the image number from 1 to {n}. required.\n"
            f"- \"visible\": array of integers, the anchor numbers from 1 to {top} that are visible and match. "
            "an empty array means none. required.\n"
            f"- \"is_pet\": boolean, true when this {self.species}, {self.name}, is clearly in the image. required.\n"
            f"- \"quality\": integer from {QUALITY_MIN} to {QUALITY_MAX}, the overall training value. required.\n"
            "- \"exposure\": one of \"good\", \"dark\", \"blown\".\n"
            "- \"sharp\": boolean, true when the animal is in focus.\n"
            "- \"framing\": short phrase, for example full_body, upper_body, face_closeup, partial.\n"
            "- \"pose\": short phrase, for example sitting, standing, lying.\n"
            "- \"note\": short string for anatomy, lettering or gear problems.\n"
            "Return no text outside the JSON object."
        )

    def schema(self):
        """the json schema for the reply that prompt() asks for. JSON schema for constrained decoding."""
        top = len(self.anchors)
        return {
            "type": "object",
            "properties": {
                "results": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "k": {"type": "integer", "minimum": 1},
                            "visible": {"type": "array", "items": {"type": "integer", "minimum": 1, "maximum": top}},
                            "is_pet": {"type": "boolean"},
                            "exposure": {"type": "string", "enum": list(EXPOSURE)},
                            "sharp": {"type": "boolean"},
                            "framing": {"type": "string"},
                            "pose": {"type": "string"},
                            "quality": {"type": "integer", "minimum": QUALITY_MIN, "maximum": QUALITY_MAX},
                            "note": {"type": "string"},
                        },
                        "required": ["k", "visible", "is_pet", "quality"],
                    },
                }
            },
            "required": ["results"],
        }
