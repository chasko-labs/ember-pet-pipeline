"""fleet helpers: sharding, batching, resume, fan-out order, error rows. offline."""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from emberfleet import fleet as fl

ROOT = Path(__file__).resolve().parent.parent


def test_shard_items_partitions_by_index():
    names = [f"photo-{i:04d}.jpg" for i in range(10)]
    assert fl.shard_items(names) == names
    assert fl.shard_items(names, "1/2") == names[1::2]
    parts = [fl.shard_items(names, f"{i}/3") for i in range(3)]
    assert sorted(sum(parts, [])) == sorted(names)
    assert all(not set(a) & set(b) for i, a in enumerate(parts) for b in parts[i + 1:])


@pytest.mark.parametrize("spec", ["3/3", "a/b", "0/0", "-1/2", "1", ""])
def test_shard_items_rejects_bad_specs(spec):
    with pytest.raises(ValueError):
        fl.shard_items(["a"], spec)


def test_make_batches_splits_in_order():
    assert fl.make_batches(range(5), 2) == [[0, 1], [2, 3], [4]]
    assert fl.make_batches([], 8) == []
    with pytest.raises(ValueError):
        fl.make_batches([1], 0)


def test_load_done_drops_error_rows_and_rewrites(tmp_path):
    p = tmp_path / "out.jsonl"
    p.write_text('{"file": "a.jpg", "k": 1}\n{"file": "b.jpg", "error": "HTTP 500"}\n{"file": "c.jpg"}\n')
    kept, done = fl.load_done(p)
    assert [r["file"] for r in kept] == ["a.jpg", "c.jpg"]
    assert done == {"a.jpg", "c.jpg"}
    assert p.read_text().count("\n") == 2 and "error" not in p.read_text()


def test_load_done_does_not_rewrite_a_clean_file(tmp_path):
    p = tmp_path / "out.jsonl"
    original = '{"file": "a.jpg"}\n\n{"file": "b.jpg"}\n'
    p.write_text(original)
    kept, done = fl.load_done(p)
    assert done == {"a.jpg", "b.jpg"}
    assert p.read_text() == original   # the blank line survives, so the file was not rewritten


def test_load_done_missing_file_and_custom_key(tmp_path):
    assert fl.load_done(tmp_path / "nope.jsonl") == ([], set())
    p = tmp_path / "out.jsonl"
    p.write_text('{"id": "x-1"}\n')
    assert fl.load_done(p, key="id")[1] == {"x-1"}


def test_pending_by_set_and_by_predicate():
    items = ["a.jpg", "b.jpg", "c.jpg"]
    assert fl.pending(items, {"b.jpg"}) == ["a.jpg", "c.jpg"]
    assert fl.pending(items, set(), is_done=lambda it: it == "c.jpg") == ["a.jpg", "b.jpg"]


def test_match_rows_pairs_in_range_and_drops_the_rest():
    batch = ["a.jpg", "b.jpg", "c.jpg"]
    r1, r3 = {"k": 1, "x": 1}, {"k": 3}
    rows = [r1, {"k": 3 + 1}, {"k": 0}, {"k": "2"}, {"k": True}, {"k": 2.0}, r3, {"no": "k"}, "junk"]
    assert fl.match_rows(batch, rows) == [("a.jpg", r1), ("c.jpg", r3)]


def test_error_rows_one_per_item_and_cut_text():
    batch = ["a.jpg", "b.jpg", "c.jpg"]
    rows = fl.error_rows(batch, ValueError("x" * 300))
    assert [r["file"] for r in rows] == batch
    assert all(len(r["error"]) == 120 for r in rows)


def test_error_rows_key_a_path_by_its_file_name():
    rows = fl.error_rows([Path("scenes/photo-0001.jpg")], RuntimeError("boom"))
    assert rows == [{"file": "photo-0001.jpg", "error": "boom"}]


def test_run_batches_keeps_order_and_calls_on_rows_in_the_caller_thread():
    batches = [[f"b{i}-{j}.jpg" for j in range(2)] for i in range(6)]

    def call(batch):
        time.sleep((6 - int(batch[0][1:2])) * 0.01)   # later batches finish first
        return [{"file": x, "ok": True} for x in batch]

    seen, threads = [], []
    fl.run_batches(batches, call, workers=4, on_rows=lambda rows: (seen.append(rows), threads.append(threading.get_ident())))
    assert [r[0]["file"] for r in seen] == [b[0] for b in batches]
    assert set(threads) == {threading.get_ident()}


def test_run_batches_failing_batch_becomes_error_rows_and_the_pass_goes_on():
    batches = [["ok1.jpg"], ["bad.jpg", "bad2.jpg"], ["ok2.jpg"]]

    def call(batch):
        if batch[0] == "bad.jpg":
            raise ConnectionError("upstream timeout")
        return [{"file": batch[0]}]

    out = []
    fl.run_batches(batches, call, workers=2, on_rows=out.extend)
    assert [r["file"] for r in out] == ["ok1.jpg", "bad.jpg", "bad2.jpg", "ok2.jpg"]
    assert out[1]["error"] == "upstream timeout" and out[2]["error"] == "upstream timeout"
    assert "error" not in out[0] and "error" not in out[3]


def test_append_jsonl_writes_one_line_per_row_and_stays_ascii(tmp_path):
    p = tmp_path / "rows.jsonl"
    with open(p, "a", encoding="utf-8") as f:
        fl.append_jsonl(f, [{"file": "a.jpg", "note": "caf\u00e9"}, {"file": "b.jpg"}])
        assert p.read_text(encoding="utf-8").count("\n") == 2   # flushed before close
    lines = p.read_text(encoding="ascii").splitlines()
    assert [json.loads(x)["file"] for x in lines] == ["a.jpg", "b.jpg"]


def test_fleet_import_does_not_load_the_client():
    code = "import sys, emberfleet.fleet; sys.exit(1 if 'emberfleet.client' in sys.modules else 0)"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode == 0


def test_photo_parts_numbers_each_image_after_its_label(tmp_path):
    pytest.importorskip("emberfleet.client")
    from PIL import Image

    def load(item):
        return Image.new("RGB", (4, 4), (255, 0, 0))

    parts = fl.photo_parts(["a.jpg", "b.jpg"], load)
    assert [p.get("text") for p in parts[0::2]] == ["PHOTO 1", "PHOTO 2"]
    assert len(parts) == 4 and all("text" not in p for p in parts[1::2])


def test_photo_parts_accepts_base64_from_load():
    pytest.importorskip("emberfleet.client")
    parts = fl.photo_parts(["a.jpg"], lambda item: "AAAA", label="FRAME")
    assert parts[0]["text"] == "FRAME 1" and len(parts) == 2


def test_ref_parts_one_image_part_per_path(tmp_path):
    pytest.importorskip("emberfleet.client")
    from PIL import Image

    paths = []
    for i in range(2):
        p = tmp_path / f"ref{i}.png"
        Image.new("RGB", (8, 8), (0, 0, 255)).save(p)
        paths.append(p)
    parts = fl.ref_parts(paths, side=64)
    assert len(parts) == 2 and all("text" not in p for p in parts)
