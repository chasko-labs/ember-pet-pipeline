"""offline tests for the pipeline stages. no network: the fake Ember server from conftest answers every call.

the stage files start with a digit, so they are loaded by path.
"""

import importlib.util
import json
import socket
from pathlib import Path

import pytest
from PIL import Image

from conftest import FIXTURE_KEY

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_CONFIG = ROOT / "pipeline" / "pet.example.json"


def load_stage(name):
    path = ROOT / "pipeline" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def write_jpeg(path, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), color).save(path, "JPEG")


def triage_reply(rows):
    """a chat completion whose content is the schema object for triage rows."""
    return {
        "id": "chatcmpl-test",
        "model": "muse-ember-1.0",
        "choices": [{"message": {"content": json.dumps({"results": rows})}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "prompt_tokens_details": {"cached_tokens": 0}},
    }


def triage_row(k, **over):
    row = {"k": k, "is_pet": True, "other_animals": 0, "people": False, "view": "front", "pose": "sitting",
           "full_body": False, "occluded": False, "gear": "none", "usable": True, "why": "ok"}
    row.update(over)
    return row


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    """a working directory with three photos, two reference images, and the fake server wired in."""
    monkeypatch.chdir(tmp_path)
    for name, color in (("front.jpg", (200, 180, 160)), ("side.jpg", (190, 170, 150))):
        write_jpeg(tmp_path / "data_ref" / name, color)
    names = ["photo-001.jpg", "photo-002.jpg", "photo-003.jpg"]
    for i, name in enumerate(names):
        write_jpeg(tmp_path / "data" / "library" / name, (40 * i, 90, 120))
    return tmp_path, names


@pytest.fixture
def wired(workdir, fake_ember, monkeypatch):
    monkeypatch.setenv("MODEL_API_BASE", fake_ember.url)
    monkeypatch.setenv("MODEL_API_KEY", FIXTURE_KEY)
    monkeypatch.setenv("RUN_ID", "test-run")
    return workdir, fake_ember


def test_triage_runs_one_batch_offline(wired):
    (tmp, names), fake = wired
    triage = load_stage("02_triage.py")
    fake.enqueue(triage_reply([triage_row(1), triage_row(2, is_pet=False), triage_row(3)]))

    assert triage.main(["--config", str(EXAMPLE_CONFIG), "--batch", "8"]) == 0

    rows = read_jsonl(tmp / "data" / "manifest" / "triage.jsonl")
    assert sorted(r["file"] for r in rows) == names
    assert {r["file"]: r["is_pet"] for r in rows}["photo-002.jpg"] is False
    assert len(fake.requests) == 1, "three photos, one batch, one request"
    # the two reference images go first, then the prompt-labelled photos
    content = fake.requests[0]["body"]["messages"][0]["content"]
    assert sum(1 for p in content if p["type"] == "image_url") == 2 + 3
    assert fake.requests[0]["auth"] == f"Bearer {FIXTURE_KEY}"
    calls = read_jsonl(tmp / "trace" / "ember_calls.jsonl")
    assert len(calls) == 1 and calls[0]["stage"] == "triage" and calls[0]["files"] == names


def test_triage_resumes_without_new_calls(wired):
    (tmp, names), fake = wired
    triage = load_stage("02_triage.py")
    fake.enqueue(triage_reply([triage_row(1), triage_row(2), triage_row(3)]))
    triage.main(["--config", str(EXAMPLE_CONFIG)])
    before = len(fake.requests)

    triage.main(["--config", str(EXAMPLE_CONFIG)])

    assert len(fake.requests) == before, "every photo is already in the manifest"


def test_triage_error_rows_are_retried_on_the_next_run(wired):
    (tmp, names), fake = wired
    triage = load_stage("02_triage.py")
    fake.enqueue({"error": {"message": "bad request"}}, status=400)  # a 4xx is permanent: no retry
    triage.main(["--config", str(EXAMPLE_CONFIG)])
    manifest = read_jsonl(tmp / "data" / "manifest" / "triage.jsonl")
    assert len(manifest) == 3 and all("error" in r for r in manifest)

    fake.enqueue(triage_reply([triage_row(1), triage_row(2), triage_row(3)]))
    triage.main(["--config", str(EXAMPLE_CONFIG)])

    rows = read_jsonl(tmp / "data" / "manifest" / "triage.jsonl")
    assert len(rows) == 3 and all("error" not in r and r["is_pet"] for r in rows)


def test_triage_samples_with_limit(wired):
    (tmp, names), fake = wired
    triage = load_stage("02_triage.py")
    fake.enqueue(triage_reply([triage_row(1)]))

    triage.main(["--config", str(EXAMPLE_CONFIG), "--limit", "1", "--batch", "8"])

    rows = read_jsonl(tmp / "data" / "manifest" / "triage.jsonl")
    assert [r["file"] for r in rows] == names[:1]


def gate_fixture(**triage_over):
    triage = dict(triage_row(1), **triage_over)
    score = {"file": "x", "k": 1, "visible": [1, 2, 3, 4, 5], "is_pet": True, "exposure": "good",
             "sharp": True, "quality": 4}
    caption = {"file": "x", "caption": "mochi_cat, photo, sitting", "has_text": False}
    return triage, score, caption


def test_gate_accepts_a_clean_photo():
    gate = load_stage("05_dataset_gate.py")
    triage, score, caption = gate_fixture()
    assert gate.decide(triage, score, caption) == (True, [])


@pytest.mark.parametrize(
    "triage_over, score_over, caption_over, reason",
    [
        ({"is_pet": False}, {}, {}, "pet not in frame"),
        ({"usable": False}, {}, {}, "frame not usable"),
        ({"other_animals": 1}, {}, {}, "other animal"),
        ({"people": True}, {}, {}, "person in frame"),
        ({"gear": "harness"}, {}, {}, "gear on pet"),
        ({}, {"visible": [1, 2]}, {}, "anchors visible"),
        ({}, {"quality": 2}, {}, "quality below"),
        ({}, {"sharp": False}, {}, "not sharp"),
        ({}, {"exposure": "dark"}, {}, "exposure dark"),
        ({}, {}, {"has_text": True}, "text or logo"),
    ],
)
def test_gate_rejects_each_failure(triage_over, score_over, caption_over, reason):
    gate = load_stage("05_dataset_gate.py")
    triage, score, caption = gate_fixture(**triage_over)
    score.update(score_over)
    caption.update(caption_over)
    accept, reasons = gate.decide(triage, score, caption)
    assert accept is False
    assert any(reason in r for r in reasons), reasons


def test_gate_rejects_missing_rows():
    gate = load_stage("05_dataset_gate.py")
    assert gate.decide(None) == (False, ["no triage row"])
    triage, _, _ = gate_fixture()
    accept, reasons = gate.decide(triage, None, None)
    assert accept is False and "no score row" in reasons and "no caption row" in reasons


def test_gate_main_writes_decisions_without_network(workdir, monkeypatch):
    tmp, _ = workdir
    gate = load_stage("05_dataset_gate.py")
    manifest = tmp / "data" / "manifest"
    manifest.mkdir(parents=True)
    triage_rows = [dict(triage_row(1), file="good.jpg"), dict(triage_row(2), file="bad.jpg", people=True)]
    score_rows = [{"file": "good.jpg", "visible": [1, 2, 3, 4], "is_pet": True, "quality": 3, "sharp": True,
                   "exposure": "good"},
                  {"file": "bad.jpg", "visible": [1, 2, 3, 4], "is_pet": True, "quality": 5, "sharp": True,
                   "exposure": "good"}]
    caption_rows = [{"file": "good.jpg", "caption": "c", "has_text": False},
                    {"file": "bad.jpg", "caption": "c", "has_text": False}]
    for name, rows in (("triage", triage_rows), ("score", score_rows), ("caption", caption_rows)):
        (manifest / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

    def no_network(*args, **kwargs):
        raise AssertionError("the dataset gate must not open a socket")

    monkeypatch.setattr(socket, "socket", no_network)
    assert gate.main(["--config", str(EXAMPLE_CONFIG)]) == 0

    decided = {r["file"]: r for r in read_jsonl(manifest / "gate.jsonl")}
    assert decided["good.jpg"]["accept"] is True and decided["good.jpg"]["reasons"] == []
    assert decided["bad.jpg"]["accept"] is False
    assert any("person in frame" in r for r in decided["bad.jpg"]["reasons"])


def test_all_four_stage_files_compile():
    import py_compile

    for name in ("02_triage.py", "03_score.py", "04_caption.py", "05_dataset_gate.py"):
        py_compile.compile(str(ROOT / "pipeline" / name), doraise=True)
