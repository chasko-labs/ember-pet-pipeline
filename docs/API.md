# the emberfleet api

this is the contract the package implements. the pipeline and the examples import only these names.

## emberfleet.client

```python
PRICE = {"in": 0.10, "cached": 0.004, "out": 0.50}   # usd per 1M tokens, standard mode

class PermanentError(Exception):
    """a 4xx other than 408/409/429: retrying cannot succeed"""

def jpeg_b64(img, side=512) -> str: ...
def img_part(b64) -> dict: ...
def parse_json(text) -> object:
    """strip code fences, parse; repair the one seen defect: objects in an array with no comma"""

class EmberClient:
    def __init__(self, *, api_base="https://api.meta.ai/v1", api_key=None, model="muse-ember-1.0",
                 effort="minimal", price=None, max_images=50, trace_path=None, run_id=None,
                 stage=None, timeout=600, retries=8): ...
    def cost(self, usage) -> float: ...
    def redact(self, line) -> str: ...
    def ember(self, content, *, retries=None, effort=None, files=None, schema=None,
             cache_key=None, seed=None) -> str: ...
    def ember_json(self, parts, files, *, attempts=2, effort=None, schema=None,
                  cache_key=None, seed=None) -> object: ...
```

- `api_key` defaults to `MODEL_API_KEY`. `api_base` defaults to `MODEL_API_BASE` when set. `model` defaults to `EMBER_MODEL` when set. `run_id` defaults to `RUN_ID` or `"unset"`. `trace_path` defaults to `trace/ember_calls.jsonl` under the current directory.
- `ember` traces every attempt, success or failure, before it returns or raises. `retries=None` uses the client default. backoff is 0.5 s doubling to a 60 s cap plus jitter; `Retry-After` is honored.
- `schema` sets `response_format` to a json schema. `cache_key` sets `prompt_cache_key`. `seed` is passed through.
- `ember_json` re-asks once when a reply will not parse and no schema constrained it.
- `redact` replaces the api key and any `Bearer <token>` with `[REDACTED]`.

## emberfleet.fleet

```python
def shard_items(names, shard="0/1") -> list: ...
def make_batches(items, size) -> list[list]: ...
def load_done(path, key="file") -> tuple[list[dict], set]: ...
def pending(items, done, is_done=None) -> list: ...
def ref_parts(paths, side=512) -> list[dict]: ...
def photo_parts(batch, load, label="PHOTO") -> list[dict]: ...
def match_rows(batch, rows, key="k") -> list[tuple]: ...
def error_rows(batch, exc, name=None, n=120) -> list[dict]: ...
def run_batches(batches, call, *, workers, on_rows) -> None: ...
def append_jsonl(f, rows) -> None: ...
```

- `shard_items` keeps index `i` where `i % n == shard_index` for `"i/n"`. `"0/1"` keeps everything.
- `load_done` reads jsonl, drops rows with an `error` key, rewrites the file only when it dropped rows, and returns `(kept_rows, done_keys)`.
- `pending` drops items already done. `is_done(item)` can replace the set check, for example sidecar file existence.
- `ref_parts` loads reference images once, as message parts, to prepend to every request.
- `photo_parts` appends `{"type":"text","text":f"{label} {k}"}` then the image part for each item, numbered from 1. `load(item)` returns a PIL image or base64 jpeg.
- `match_rows` pairs each row with `batch[row[key]-1]` when `1 <= row[key] <= len(batch)` and drops the rest. a caller that needs every item re-asks the missing ones on the next run.
- `error_rows` makes one `{"file": ..., "error": str(exc)[:n]}` per item in a failed batch.
- `run_batches` runs `call(batch)` over a thread pool. `map` keeps input order. `on_rows(rows)` runs in the calling thread, so jsonl writes need no lock. one failing batch becomes error rows and does not stop the pass.
- `append_jsonl` writes rows and flushes.

## emberfleet.trace

```python
def summarize(trace_path, run=None) -> dict:
    """{'calls': int, 'failed': int, 'input_tokens': int, 'cached_tokens': int,
       'output_tokens': int, 'cost_usd': float} for the run, or all runs"""

def check_trace(trace_path, manifest_path, run, stage) -> bool:
    """print one line; True when every manifest row has a successful call naming its file
       and no manifest row is an error row. also False when a successful call has no file list"""
```

## emberfleet.gates

```python
PATTERNS: dict[str, re.Pattern]   # /home/, /Users/, 12-digit number, sk- key, Bearer, camera-roll name
                                  # allowed shapes: "Bearer [REDACTED]" and the fixture key "sk-EXAMPLE-not-a-key"

def denylist(env=None) -> dict[str, re.Pattern]: ...
def scan(path, extra=None) -> dict[str, int]: ...
def main(argv=None) -> int: ...
```

- `denylist` reads `LEAK_DENYLIST_FILE`, one regex per line, `#` comments and blank lines ignored, matched case-insensitively. a named file that is missing is an error. hits are reported by entry number, never by text.
- `scan` returns `{pattern name: matching line count}`.
- `main` scans the given paths, or `trace/canonical/ember_calls.jsonl`, prints one line per file, and returns 0 when clean, 1 otherwise.

## emberfleet.scorecard

```python
@dataclass
class PetScorecard:
    name: str
    species: str
    anchors: list[str]
    reference_images: list[str] = field(default_factory=list)

    @classmethod
    def from_json(cls, path) -> "PetScorecard": ...
    def prompt(self, n, label="PHOTO") -> str: ...
    def schema(self) -> dict: ...
```

- `prompt` numbers the anchors and asks for one object per image: `{"k": int, "visible": [ints], "is_pet": bool, ...}`. `schema` returns the matching json schema for constrained decoding.
