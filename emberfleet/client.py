"""stdlib Ember client: retries with backoff, cost from usage, bearer redaction, json-schema output.

every attempt, success or failure, writes one json line to the trace before the call returns or raises.
the contract is docs/API.md. configuration comes from parameters or the environment, never from files in the repo.
"""
import base64
import io
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_API_BASE = "https://api.meta.ai/v1"
DEFAULT_MODEL = "muse-ember-1.0"

# usd per 1M tokens, Standard mode. 1.0 base covers requests up to
# 200K input tokens; over 200K the whole 1.0 request bills at the
# long-context tier. 1.1 long-context tier is unpublished: unknown
# stays unknown, so 1.1 always uses its base table here.
PRICES = {
    "muse-ember-1.0": {"in": 0.10, "cached": 0.004, "out": 0.50},
    "muse-ember-1.1": {"in": 0.07, "cached": 0.002, "out": 0.35},
}
PRICE = PRICES["muse-ember-1.0"]
LONG_CONTEXT_10 = {"in": 0.30, "cached": 0.012, "out": 1.50}
LONG_CONTEXT_INPUT_TOKENS = 200_000


def price_for(model, prompt_tokens=0):
    """base table by model, long-context tier for 1.0 over 200K inputs.

    an unknown model has no published table: return None so cost stays
    unknown (null in the trace), never a guessed table."""
    table = PRICES.get(model)
    if model == "muse-ember-1.0" and (prompt_tokens or 0) > LONG_CONTEXT_INPUT_TOKENS:
        return LONG_CONTEXT_10
    return table
MAX_IMAGES = 50
MAX_BACKOFF = 60.0
RETRY_STATUS_OK = (408, 409, 429)

_trace_lock = threading.Lock()


class PermanentError(Exception):
    """a 4xx other than 408/409/429: the request itself is wrong, so retrying cannot succeed"""


def jpeg_b64(img, side=512):
    """a PIL image as a base64 jpeg, scaled so neither side exceeds `side`"""
    im = img.copy()
    im.thumbnail((side, side))
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def img_part(b64):
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}}


def parse_json(text):
    """strip code fences, parse. repairs the one seen defect: objects in an array with no comma between them"""
    s = text.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1].rsplit("```", 1)[0]
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        fixed = re.sub(r"\}\)?\s*,?\s*\{", "}, {", s)
        return json.loads(fixed)


def write_trace(path, line):
    """append one json line. a write failure raises: a stage cannot succeed without its trace"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _trace_lock, open(path, "a") as f:
        f.write(line + "\n")
        f.flush()
        os.fsync(f.fileno())


def _texts(content):
    return [c["text"] for c in content if c.get("type") == "text"]


def _images(content):
    return sum(1 for c in content if c.get("type") == "image_url")


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class EmberClient:
    def __init__(self, *, api_base=None, api_key=None, model=None,
                 effort="minimal", price=None, max_images=MAX_IMAGES, trace_path=None, run_id=None,
                 stage=None, timeout=600, retries=8):
        self.api_base = api_base or os.environ.get("MODEL_API_BASE") or DEFAULT_API_BASE
        self.api_key = api_key if api_key is not None else os.environ.get("MODEL_API_KEY", "")
        self.model = model or os.environ.get("EMBER_MODEL") or DEFAULT_MODEL
        self.effort = effort
        self.price = price or price_for(self.model)
        self._price_override = price
        self.max_images = max_images
        self.trace_path = Path(trace_path) if trace_path else Path.cwd() / "trace" / "ember_calls.jsonl"
        self.run_id = run_id or os.environ.get("RUN_ID") or "unset"
        self.stage = stage or Path(sys.argv[0]).stem
        self.timeout = timeout
        self.retries = retries

    def cost(self, usage):
        u = usage or {}
        prompt = u.get("prompt_tokens", 0) or 0
        table = self._price_override or price_for(self.model, prompt)
        if table is None:
            return None
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
        return ((prompt - cached) * table["in"] + cached * table["cached"]
                + u.get("completion_tokens", 0) * table["out"]) / 1e6

    def redact(self, line):
        """replace the api key value and any 'Bearer <token>' with [REDACTED]"""
        if len(self.api_key) >= 8:
            line = line.replace(self.api_key, "[REDACTED]")
            line = line.replace(json.dumps(self.api_key)[1:-1], "[REDACTED]")
        return re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}", r"\1[REDACTED]", line)

    def _write(self, rec):
        write_trace(self.trace_path, self.redact(json.dumps(rec)))

    def _trace_base(self, content, retries, params, files):
        return dict(ts=_now(), run=self.run_id, stage=self.stage, model=self.model, params=params,
                    files=files, retries=retries, images=_images(content), prompt=(_texts(content) or [""])[0],
                    labels=_texts(content)[1:])

    def ember(self, content, *, retries=None, effort=None, files=None, schema=None,
              cache_key=None, seed=None):
        """one traced Ember call with retries. returns the reply text"""
        retries = self.retries if retries is None else retries
        n_img = _images(content)
        if n_img > self.max_images:
            raise PermanentError(f"{n_img} images, over the {self.max_images} per request limit")
        req_body = {"model": self.model, "reasoning_effort": effort or self.effort,
                    "messages": [{"role": "user", "content": content}]}
        if schema:
            req_body["response_format"] = {"type": "json_schema", "json_schema": {"name": "result", "schema": schema}}
        if cache_key:
            req_body["prompt_cache_key"] = cache_key
        if seed is not None:
            req_body["seed"] = seed
        body = json.dumps(req_body).encode()
        params = {k: v for k, v in req_body.items() if k != "messages"}
        headers = {"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json"}
        for i in range(retries):
            wait = min(MAX_BACKOFF, 0.5 * 2 ** i) + random.uniform(0, 0.5)
            try:
                req = urllib.request.Request(self.api_base + "/chat/completions", body, headers)
                t0 = time.time()
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    j = json.load(r)
                    limits = {k: r.headers.get(k) for k in
                              ("x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens")}
                secs = time.time() - t0
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")
                self._write(dict(self._trace_base(content, i, params, files), usage=None,
                                 error=f"HTTP {e.code}: {detail}"))
                if 400 <= e.code < 500 and e.code not in RETRY_STATUS_OK:
                    raise PermanentError(f"HTTP {e.code}: {detail[:300]}")
                ra = e.headers.get("Retry-After")
                if ra and ra.replace(".", "", 1).isdigit():
                    wait = max(wait, float(ra))
                if i == retries - 1:
                    raise
            except Exception as e:
                self._write(dict(self._trace_base(content, i, params, files), usage=None, error=str(e)))
                if i == retries - 1:
                    raise
            else:
                reply = j["choices"][0]["message"]["content"]
                cost = self.cost(j.get("usage"))
                self._write(dict(self._trace_base(content, i, params, files),
                                 usage=j.get("usage"),
                                 cost_usd=round(cost, 6) if cost is not None else None,
                                 secs=round(secs, 2), limits=limits, id=j.get("id"),
                                 finish_reason=(j.get("choices") or [{}])[0].get("finish_reason"),
                                 reply=reply))
                return reply
            time.sleep(wait)

    def ember_json(self, parts, files, *, attempts=2, effort=None, schema=None, cache_key=None, seed=None):
        """an Ember call whose reply must be JSON. without a schema, a reply that will not parse is asked
        again, up to `attempts` calls in all. a schema constrains decoding, so it gets one call."""
        if schema:
            attempts = 1
        last = None
        for _ in range(attempts):
            reply = self.ember(parts, effort=effort, files=files, schema=schema, cache_key=cache_key, seed=seed)
            try:
                return parse_json(reply)
            except json.JSONDecodeError as e:
                last = e
        raise last
