"""pet scorecard: loading, prompt numbering, and the agreement between the prompt and the schema. offline."""
import copy
import json
from pathlib import Path

import pytest

from emberfleet.scorecard import PetScorecard

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "pipeline" / "pet.example.json"


def card(**over):
    base = {"name": "Mochi", "species": "cat", "anchors": ["blaze", "nose", "tail"],
            "reference_images": ["ref/a.jpg"]}
    base.update(over)
    return PetScorecard(**base)


def test_loads_the_example_scorecard_under_pet():
    c = PetScorecard.from_json(EXAMPLE)
    assert (c.name, c.species) == ("Mochi", "cat")
    assert len(c.anchors) == 7
    assert c.reference_images == ["data_ref/front.jpg", "data_ref/side.jpg"]


def test_loads_a_flat_file_and_accepts_references_as_the_key(tmp_path):
    p = tmp_path / "pet.json"
    p.write_text(json.dumps({"name": "Pip", "species": "dog", "anchors": ["ear set"], "references": ["r.jpg"]}))
    c = PetScorecard.from_json(p)
    assert c.species == "dog" and c.reference_images == ["r.jpg"]


@pytest.mark.parametrize("bad", [
    {"species": "cat", "anchors": ["x"]},                 # no name
    {"name": "a", "anchors": ["x"]},                     # no species
    {"name": "a", "species": "cat", "anchors": []},      # empty anchors
    {"name": "a", "species": "cat", "anchors": [""]},    # blank anchor
    {"name": "a", "species": "cat", "anchors": "x"},     # not a list
])
def test_rejects_an_incomplete_scorecard(tmp_path, bad):
    p = tmp_path / "pet.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        PetScorecard.from_json(p)


def test_prompt_numbers_every_anchor_in_order():
    c = card()
    text = c.prompt(2)
    for i, a in enumerate(c.anchors, 1):
        assert f"\n{i}. {a}\n" in text


def test_prompt_names_the_label_the_count_and_the_reply_shape():
    text = card().prompt(4, label="FRAME")
    assert "'FRAME <k>'" in text and "numbered 1 to 4" in text and "exactly 4 objects" in text
    assert '{"results": [' in text


def test_prompt_rejects_a_bad_count():
    with pytest.raises(ValueError):
        card().prompt(0)


def test_schema_top_level_is_an_object_with_results():
    s = card().schema()
    assert s["type"] == "object" and s["required"] == ["results"]
    item = s["properties"]["results"]["items"]
    assert item["type"] == "object"
    assert item["required"] == ["k", "visible", "is_pet", "quality"]


def test_prompt_states_every_schema_field_and_enum():
    c = card()
    text = c.prompt(3)
    item = c.schema()["properties"]["results"]["items"]
    for name in item["properties"]:
        assert f'"{name}"' in text, name
    for name in item["required"]:
        assert f'- "{name}":' in text and " required." in text.split(f'- "{name}":')[1].split("\n")[0], name
    for value in item["properties"]["exposure"]["enum"]:
        assert f'"{value}"' in text
    assert "anchor numbers from 1 to 3" in text
    assert "integer from 1 to 5" in text


def test_schema_bounds_visible_to_the_anchor_count():
    c = card()
    vis = c.schema()["properties"]["results"]["items"]["properties"]["visible"]["items"]
    assert vis["minimum"] == 1 and vis["maximum"] == len(c.anchors)


def _valid(schema, value):
    """a small validator for the keywords the schema uses. returns the first problem, or None."""
    t = schema.get("type")
    if t == "object":
        if not isinstance(value, dict): return "not an object"
        for key in schema.get("required", []):
            if key not in value: return f"missing {key}"
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                err = _valid(sub, value[key])
                if err: return f"{key}: {err}"
        return None
    if t == "array":
        if not isinstance(value, list): return "not an array"
        for x in value:
            err = _valid(schema["items"], x)
            if err: return err
        return None
    if t == "integer":
        if isinstance(value, bool) or not isinstance(value, int): return "not an integer"
    elif t == "boolean":
        if not isinstance(value, bool): return "not a boolean"
    elif t == "string":
        if not isinstance(value, str): return "not a string"
    if "enum" in schema and value not in schema["enum"]: return f"{value!r} not in enum"
    if "minimum" in schema and value < schema["minimum"]: return f"{value} below minimum"
    if "maximum" in schema and value > schema["maximum"]: return f"{value} above maximum"
    return None


def good_reply():
    return {"results": [
        {"k": 1, "visible": [1, 3], "is_pet": True, "quality": 4},
        {"k": 2, "visible": [], "is_pet": False, "quality": 1, "exposure": "dark", "sharp": False,
         "framing": "partial", "pose": "lying", "note": "gear hides the tail"},
    ]}


def test_schema_accepts_the_reply_the_prompt_asks_for():
    assert _valid(card().schema(), good_reply()) is None


@pytest.mark.parametrize("edit", [
    lambda r: r["results"][0].pop("is_pet"),
    lambda r: r["results"][0].update(visible=[4]),        # anchor 4 is past the 3 anchors
    lambda r: r["results"][0].update(quality=0),
    lambda r: r["results"][0].update(quality=6),
    lambda r: r["results"][1].update(exposure="bright"),
    lambda r: r["results"][1].update(k="2"),
    lambda r: r.pop("results"),
])
def test_schema_rejects_replies_the_prompt_rules_out(edit):
    reply = copy.deepcopy(good_reply())
    edit(reply)
    assert _valid(card().schema(), reply) is not None
