"""emberfleet.trace: the run summary and the manifest join. a trace line is what emberfleet.client writes"""
import json

import pytest

from emberfleet.trace import check_trace, summarize


def ok(run="run-2", stage="02_triage", files=("a.jpg",), prompt=100, cached=0, out=10, cost=0.01):
    return dict(run=run, stage=stage, files=list(files) if files is not None else None,
                usage={"prompt_tokens": prompt, "completion_tokens": out,
                       "prompt_tokens_details": {"cached_tokens": cached}},
                cost_usd=cost)


def failed(run="run-2", stage="02_triage", files=("b.jpg",)):
    return dict(run=run, stage=stage, files=list(files), usage=None, error="HTTP 429: slow down")


def write(path, recs):
    path.write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    return path


def manifest(tmp_path, rows):
    return write(tmp_path / "triage.jsonl", rows)


@pytest.fixture
def trace(tmp_path):
    return tmp_path / "ember_calls.jsonl"


def test_summarize_counts_attempts_failures_tokens_and_cost(trace):
    write(trace, [ok(prompt=100, cached=40, out=10, cost=0.5), failed(), ok(prompt=50, cached=0, out=5, cost=0.25)])
    s = summarize(trace)
    assert s == {"calls": 3, "failed": 1, "input_tokens": 150, "cached_tokens": 40,
                 "output_tokens": 15, "cost_usd": 0.75}


def test_summarize_filters_by_run(trace):
    write(trace, [ok(run="run-2", cost=0.5), ok(run="run-3", cost=0.25), failed(run="run-3")])
    assert summarize(trace, run="run-2")["calls"] == 1
    assert summarize(trace, run="run-3") == {"calls": 2, "failed": 1, "input_tokens": 100, "cached_tokens": 0,
                                             "output_tokens": 10, "cost_usd": 0.25}


def test_summarize_of_a_missing_trace_is_all_zero(tmp_path):
    s = summarize(tmp_path / "none.jsonl")
    assert s["calls"] == 0 and s["cost_usd"] == 0


def test_check_trace_passes_when_every_row_is_traced_by_name(trace, tmp_path, capsys):
    write(trace, [ok(files=["a.jpg", "b.jpg"])])
    man = manifest(tmp_path, [{"file": "a.jpg"}, {"file": "b.jpg"}])
    assert check_trace(trace, man, "run-2", "02_triage") is True
    out = capsys.readouterr().out
    assert "ok" in out and out.count("\n") == 1


def test_check_trace_fails_on_an_untraced_row(trace, tmp_path):
    write(trace, [ok(files=["a.jpg"])])
    man = manifest(tmp_path, [{"file": "a.jpg"}, {"file": "b.jpg"}])
    assert check_trace(trace, man, "run-2", "02_triage") is False


def test_check_trace_fails_on_an_error_row(trace, tmp_path):
    write(trace, [ok(files=["a.jpg"])])
    man = manifest(tmp_path, [{"file": "a.jpg", "error": "bad reply"}])
    assert check_trace(trace, man, "run-2", "02_triage") is False


def test_check_trace_fails_on_a_successful_call_with_no_file_list(trace, tmp_path):
    write(trace, [ok(files=["a.jpg"]), ok(files=None)])
    man = manifest(tmp_path, [{"file": "a.jpg"}])
    assert check_trace(trace, man, "run-2", "02_triage") is False


def test_check_trace_ignores_failed_calls_and_other_runs(trace, tmp_path):
    write(trace, [ok(run="run-2", files=["a.jpg"]), failed(run="run-2", files=["b.jpg"]),
                  ok(run="run-3", files=["b.jpg"])])
    man = manifest(tmp_path, [{"file": "a.jpg"}, {"file": "b.jpg"}])
    assert check_trace(trace, man, "run-2", "02_triage") is False


def test_check_trace_counts_only_the_named_stage(trace, tmp_path):
    write(trace, [ok(stage="03b_score", files=["a.jpg"])])
    man = manifest(tmp_path, [{"file": "a.jpg"}])
    assert check_trace(trace, man, "run-2", "02_triage") is False


def test_check_trace_fails_when_the_manifest_is_missing(trace, tmp_path, capsys):
    write(trace, [ok(files=["a.jpg"])])
    assert check_trace(trace, tmp_path / "missing.jsonl", "run-2", "03b_score") is False
    assert "manifest missing" in capsys.readouterr().out
