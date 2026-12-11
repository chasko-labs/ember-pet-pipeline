"""emberfleet.client: retries, backoff, cost, redaction, json output and the trace, all against the fake server"""
import base64
import io
import json
import urllib.error

import pytest
from PIL import Image

from emberfleet import client as ec
from emberfleet.client import EmberClient, PermanentError, img_part, jpeg_b64, parse_json
from conftest import FIXTURE_KEY

TEXT = [{"type": "text", "text": "prompt"}]
TOKEN = "Q" * 20            # a bearer-shaped value that is not a credential
ENV_KEY = "env-" + "k" * 12  # an api key set through the environment, used only in these tests


def chat(content):
    return {"id": "chatcmpl-test", "model": "muse-ember-1.0",
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2,
                      "prompt_tokens_details": {"cached_tokens": 0}}}


def trace_lines(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@pytest.fixture
def sleeps(monkeypatch):
    waits = []
    monkeypatch.setattr(ec.time, "sleep", waits.append)
    return waits


def test_ember_sends_bearer_auth_and_returns_the_reply(client, fake_ember):
    fake_ember.enqueue(chat("[1]"))
    assert client.ember(TEXT) == "[1]"
    req = fake_ember.requests[0]
    assert req["auth"] == "Bearer " + FIXTURE_KEY
    assert req["body"]["reasoning_effort"] == "minimal"
    assert req["body"]["model"] == "muse-ember-1.0"
    assert req["path"] == "/v1/chat/completions"


def test_schema_cache_key_and_seed_reach_the_request(client, fake_ember):
    schema = {"type": "object"}
    client.ember(TEXT, schema=schema, cache_key="k-1", seed=7)
    body = fake_ember.requests[0]["body"]
    assert body["response_format"] == {"type": "json_schema", "json_schema": {"name": "result", "schema": schema}}
    assert body["prompt_cache_key"] == "k-1"
    assert body["seed"] == 7


def test_success_trace_line_has_usage_cost_and_files(client, trace_path):
    reply = chat("[]")
    client.ember(TEXT, files=["a.jpg"])
    (line,) = trace_lines(trace_path)
    assert line["run"] == "test-run" and line["stage"] == "test"
    assert line["files"] == ["a.jpg"]
    assert line["usage"] == reply["usage"]
    assert line["cost_usd"] == pytest.approx(client.cost(reply["usage"]), abs=1e-6)
    assert "error" not in line


def test_retryable_5xx_is_retried_and_every_attempt_is_traced(client, fake_ember, trace_path, sleeps):
    fake_ember.enqueue({"error": "busy"}, status=500)
    fake_ember.enqueue(chat("ok"))
    assert client.ember(TEXT, files=["a.jpg"]) == "ok"
    lines = trace_lines(trace_path)
    assert len(lines) == 2
    assert "HTTP 500" in lines[0]["error"]
    assert "error" not in lines[1]
    assert len(sleeps) == 1


def test_429_is_retried(client, fake_ember, sleeps):
    fake_ember.enqueue({"error": "slow down"}, status=429)
    fake_ember.enqueue(chat("ok"))
    assert client.ember(TEXT) == "ok"
    assert len(fake_ember.requests) == 2


def test_4xx_is_permanent_and_not_retried(client, fake_ember, trace_path, sleeps):
    fake_ember.enqueue({"error": "bad request"}, status=400)
    with pytest.raises(PermanentError):
        client.ember(TEXT)
    assert len(fake_ember.requests) == 1
    assert sleeps == []
    (line,) = trace_lines(trace_path)
    assert "HTTP 400" in line["error"]


def test_retries_run_out_and_the_last_error_is_raised(client, fake_ember, trace_path, sleeps):
    for _ in range(2):
        fake_ember.enqueue({"error": "busy"}, status=503)
    with pytest.raises(urllib.error.HTTPError):
        client.ember(TEXT, retries=2)
    assert len(fake_ember.requests) == 2
    assert len(trace_lines(trace_path)) == 2
    assert len(sleeps) == 1


def test_backoff_doubles_to_a_60_second_cap_with_jitter(client, fake_ember, sleeps):
    for _ in range(10):
        fake_ember.enqueue({"error": "busy"}, status=500)
    with pytest.raises(urllib.error.HTTPError):
        client.ember(TEXT, retries=10)
    assert len(sleeps) == 9
    assert 0.5 <= sleeps[0] < 1.0
    assert 1.0 <= sleeps[1] < 2.0
    assert 4.0 <= sleeps[3] < 5.0
    assert all(60.0 <= s < 60.5 for s in sleeps[7:])


def test_retry_after_header_is_honored(monkeypatch, client):
    waits = []
    monkeypatch.setattr(ec.time, "sleep", waits.append)
    calls = []

    class Ok(io.BytesIO):
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=0):
        calls.append(req)
        if len(calls) == 1:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {"Retry-After": "7"}, io.BytesIO(b"{}"))
        return Ok(json.dumps(chat("done")).encode())

    monkeypatch.setattr(ec.urllib.request, "urlopen", fake_urlopen)
    assert client.ember(TEXT, retries=3) == "done"
    assert waits and waits[0] == pytest.approx(7.0)


def test_too_many_images_fails_before_any_request(client, fake_ember):
    parts = [img_part("AAAA") for _ in range(51)]
    with pytest.raises(PermanentError):
        client.ember(parts)
    assert fake_ember.requests == []


def test_ember_json_parses_a_fenced_reply(client, fake_ember):
    fake_ember.enqueue(chat('```json\n[{"k": 1}]\n```'))
    assert client.ember_json(TEXT, ["a.jpg"]) == [{"k": 1}]


def test_ember_json_asks_again_once_when_the_reply_will_not_parse(client, fake_ember):
    fake_ember.enqueue(chat("not json"))
    fake_ember.enqueue(chat('{"a": 1}'))
    assert client.ember_json(TEXT, ["a.jpg"]) == {"a": 1}
    assert len(fake_ember.requests) == 2


def test_ember_json_gives_up_after_the_second_bad_reply(client, fake_ember):
    fake_ember.enqueue(chat("nope"))
    fake_ember.enqueue(chat("still nope"))
    with pytest.raises(json.JSONDecodeError):
        client.ember_json(TEXT, ["a.jpg"])
    assert len(fake_ember.requests) == 2


def test_ember_json_with_a_schema_makes_one_call(client, fake_ember):
    fake_ember.enqueue(chat("not json"))
    with pytest.raises(json.JSONDecodeError):
        client.ember_json(TEXT, ["a.jpg"], schema={"type": "object"})
    assert len(fake_ember.requests) == 1


def test_parse_json_strips_fences_and_repairs_a_missing_comma():
    assert parse_json('```\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('[{"k": 1}\n{"k": 2}]') == [{"k": 1}, {"k": 2}]
    assert parse_json('[{"k": 1})\n, {"k": 2}]') == [{"k": 1}, {"k": 2}]


def test_cost_uses_the_cached_input_and_output_prices(client):
    usage = {"prompt_tokens": 100_000, "completion_tokens": 1_000_000,
             "prompt_tokens_details": {"cached_tokens": 40_000}}
    assert client.cost(usage) == pytest.approx(0.006 + 0.00016 + 0.5)
    assert client.cost(None) == 0


def test_cost_uses_the_11_table_for_the_11_model(trace_path):
    c11 = EmberClient(model="muse-ember-1.1", api_key=ENV_KEY, trace_path=str(trace_path))
    usage = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000,
             "prompt_tokens_details": {"cached_tokens": 400_000}}
    assert c11.cost(usage) == pytest.approx(0.042 + 0.0008 + 0.35)


def test_cost_switches_10_to_long_context_over_200k_inputs(trace_path):
    c10 = EmberClient(model="muse-ember-1.0", api_key=ENV_KEY, trace_path=str(trace_path))
    short = {"prompt_tokens": 200_000, "completion_tokens": 1_000,
             "prompt_tokens_details": {"cached_tokens": 0}}
    long = {"prompt_tokens": 200_001, "completion_tokens": 1_000,
            "prompt_tokens_details": {"cached_tokens": 0}}
    assert c10.cost(short) == pytest.approx(200_000 * 0.10 / 1e6 + 1_000 * 0.50 / 1e6)
    assert c10.cost(long) == pytest.approx(200_001 * 0.30 / 1e6 + 1_000 * 1.50 / 1e6)


def test_cost_unknown_model_stays_unknown_not_a_guessed_table(trace_path):
    assert ec.price_for("muse-ember-9.9") is None
    c = EmberClient(model="muse-ember-9.9", api_key=ENV_KEY, trace_path=str(trace_path))
    usage = {"prompt_tokens": 100_000, "completion_tokens": 1_000,
             "prompt_tokens_details": {"cached_tokens": 0}}
    assert c.cost(usage) is None


def test_trace_cost_usd_is_null_for_an_unknown_model(fake_ember, trace_path):
    c = EmberClient(api_base=fake_ember.url, model="muse-ember-9.9", api_key=FIXTURE_KEY,
                    trace_path=str(trace_path))
    fake_ember.enqueue(chat("[]"))
    assert c.ember(TEXT, files=["a.jpg"]) == "[]"
    (line,) = trace_lines(trace_path)
    assert line["cost_usd"] is None


def test_cost_explicit_price_wins_over_model_and_length(trace_path):
    fixed = {"in": 1.0, "cached": 1.0, "out": 1.0}
    c = EmberClient(model="muse-ember-1.1", price=fixed, api_key=ENV_KEY,
                    trace_path=str(trace_path))
    usage = {"prompt_tokens": 300_000, "completion_tokens": 10,
             "prompt_tokens_details": {"cached_tokens": 0}}
    assert c.cost(usage) == pytest.approx((300_000 + 10) / 1e6)


def test_redact_replaces_the_key_and_any_bearer_token(client):
    line = f'{{"a": "{FIXTURE_KEY}", "b": "Authorization: Bearer {TOKEN}"}}'
    out = client.redact(line)
    assert FIXTURE_KEY not in out
    assert TOKEN not in out
    assert "Bearer [REDACTED]" in out


def test_key_echoed_in_an_error_never_reaches_the_trace(client, fake_ember, trace_path):
    fake_ember.enqueue({"error": f"bad header Authorization: Bearer {FIXTURE_KEY}"}, status=401)
    with pytest.raises(PermanentError):
        client.ember(TEXT)
    text = trace_path.read_text()
    assert FIXTURE_KEY not in text
    assert "[REDACTED]" in text


def test_success_trace_holds_no_key_or_header(client, fake_ember, trace_path):
    fake_ember.enqueue(chat("[]"))
    client.ember(TEXT)
    text = trace_path.read_text()
    assert FIXTURE_KEY not in text
    assert "Authorization" not in text
    assert "Bearer" not in text


def test_defaults_come_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_API_KEY", ENV_KEY)
    monkeypatch.setenv("MODEL_API_BASE", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("EMBER_MODEL", "env-model")
    monkeypatch.setenv("RUN_ID", "env-run")
    monkeypatch.chdir(tmp_path)
    c = EmberClient()
    assert c.api_key == ENV_KEY
    assert c.api_base == "http://127.0.0.1:9/v1"
    assert c.model == "env-model"
    assert c.run_id == "env-run"
    assert c.trace_path == tmp_path / "trace" / "ember_calls.jsonl"


def test_explicit_parameters_beat_the_environment(monkeypatch):
    monkeypatch.setenv("RUN_ID", "env-run")
    c = EmberClient(api_base="http://x/v1", api_key=FIXTURE_KEY, model="m", run_id="arg-run")
    assert (c.api_base, c.model, c.run_id) == ("http://x/v1", "m", "arg-run")


def test_jpeg_b64_scales_down_and_encodes():
    img = Image.new("RGB", (1024, 512), (200, 10, 10))
    out = Image.open(io.BytesIO(base64.b64decode(jpeg_b64(img))))
    assert out.format == "JPEG"
    assert max(out.size) == 512


def test_img_part_is_a_data_url_image_part():
    assert img_part("QUJD") == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}}
