"""publish gate: every pattern is caught, the allowed shapes pass, the denylist works, the sample ledger is clean"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from emberfleet import gates as g

ROOT = Path(__file__).resolve().parent.parent
CAM = "IM" + "G_"   # built from pieces so this file holds no camera-roll name

CASES = {
    "/home/": "path /home/someone/x",
    "/Users/": "path /Users/someone/x",
    "12-digit number": "account 123456789012 here",
    "sk- key": "key sk-abcdef123456",
    "Bearer": "Authorization: Bearer abcdefghijklmnop",
    "camera-roll name": "file " + CAM + "0001.jpg",
}


@pytest.fixture(autouse=True)
def no_denylist(monkeypatch):
    monkeypatch.delenv("LEAK_DENYLIST_FILE", raising=False)


def write(tmp_path, *lines):
    p = tmp_path / "ledger.jsonl"
    p.write_text("\n".join(json.dumps({"prompt": line}) for line in lines) + "\n")
    return p


def test_every_pattern_has_a_case_and_is_caught(tmp_path):
    assert set(CASES) == set(g.PATTERNS)
    for name, text in CASES.items():
        assert name in g.scan(write(tmp_path, text)), name


def test_allowed_shapes_pass(tmp_path):
    ok = [
        "Authorization: Bearer [REDACTED]",
        "key sk-EXAMPLE-not-a-key",
        "id chatcmpl-01a21932-4339-734c-bee2-143678184067",
        "a task-list of 1234567 tokens, risk-free",
        "photo-0001-s1798496667.png",
    ]
    assert g.scan(write(tmp_path, *ok)) == {}


def test_fixture_key_prefix_does_not_hide_a_real_key(tmp_path):
    assert "sk- key" in g.scan(write(tmp_path, "sk-EXAMPLE-not-a-keyX"))
    assert "sk- key" in g.scan(write(tmp_path, "sk-EXAMPLE-not-a-key-2"))


def test_a_line_with_two_hits_counts_once(tmp_path):
    assert g.scan(write(tmp_path, "/home/a and /home/b")) == {"/home/": 1}


def test_main_exit_codes_and_names_the_failing_pattern(tmp_path, capsys):
    assert g.main([str(write(tmp_path, "clean"))]) == 0
    assert g.main([str(write(tmp_path, "see /home/x"))]) == 1
    assert "/home/ x1" in capsys.readouterr().out


def test_denylist_adds_patterns_and_reports_entry_numbers_only(tmp_path, monkeypatch, capsys):
    dl = tmp_path / "deny.txt"
    dl.write_text("# comment\n\nzebra-widget\n\\bplum\\b\n")
    monkeypatch.setenv("LEAK_DENYLIST_FILE", str(dl))
    assert set(g.denylist()) == {"denylist entry 1", "denylist entry 2"}
    led = write(tmp_path, "a Zebra-Widget here", "one plum", "plumage is fine")
    assert g.scan(led) == {"denylist entry 1": 1, "denylist entry 2": 1}
    assert g.main([str(led)]) == 1
    out = capsys.readouterr().out
    assert "denylist entry 1 x1" in out and "zebra" not in out.lower()


def test_without_a_denylist_the_generic_patterns_run_and_say_so(tmp_path, capsys):
    assert g.denylist() == {}
    assert g.main([str(write(tmp_path, "zebra-widget"))]) == 0
    assert "LEAK_DENYLIST_FILE is not set" in capsys.readouterr().out


def test_a_named_denylist_file_that_is_missing_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("LEAK_DENYLIST_FILE", str(tmp_path / "nope.txt"))
    with pytest.raises(OSError):
        g.denylist()


def test_main_with_a_missing_denylist_prints_the_reason_not_a_traceback(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("LEAK_DENYLIST_FILE", str(tmp_path / "nope.txt"))
    assert g.main([str(write(tmp_path, "clean"))]) == 1
    out = capsys.readouterr().out
    assert "Traceback" not in out
    assert "cannot read" in out


def test_an_invalid_denylist_regex_prints_the_entry_number_not_the_pattern(tmp_path, monkeypatch, capsys):
    deny = tmp_path / "deny.txt"
    deny.write_text("(unclosed\n")
    monkeypatch.setenv("LEAK_DENYLIST_FILE", str(deny))
    assert g.main([str(write(tmp_path, "clean"))]) == 1
    out = capsys.readouterr().out
    assert "Traceback" not in out
    assert "entry 1" in out and "(unclosed" not in out


def test_a_non_utf8_denylist_prints_the_reason(tmp_path, monkeypatch, capsys):
    deny = tmp_path / "deny.txt"
    deny.write_bytes(b"\xff\xfe\x00")
    monkeypatch.setenv("LEAK_DENYLIST_FILE", str(deny))
    assert g.main([str(write(tmp_path, "clean"))]) == 1
    out = capsys.readouterr().out
    assert "Traceback" not in out
    assert "utf-8" in out


def test_a_missing_ledger_fails_and_prints_only_the_reason(tmp_path, capsys):
    missing = tmp_path / "nope.jsonl"
    assert g.main([str(missing)]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "cannot read (No such file or directory)" in out


def test_check_ledger_script_passes_on_the_sample_trace():
    res = subprocess.run([sys.executable, "scripts/check_ledger.py", "trace/sample.jsonl"], cwd=ROOT,
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "ok   trace/sample.jsonl" in res.stdout


def test_check_ledger_script_fails_on_a_leak(tmp_path):
    res = subprocess.run([sys.executable, "scripts/check_ledger.py", str(write(tmp_path, "see /home/x"))],
                         cwd=ROOT, capture_output=True, text=True)
    assert res.returncode == 1 and "/home/ x1" in res.stdout
