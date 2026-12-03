"""emberfleet: fan a fleet of Muse Ember judges over a photo library.

the public contract is docs/API.md. import from the modules:

    from emberfleet.client import EmberClient, PermanentError, jpeg_b64, img_part, parse_json
    from emberfleet.fleet import shard_items, make_batches, load_done, pending, ref_parts, \
        photo_parts, match_rows, error_rows, run_batches, append_jsonl
    from emberfleet.trace import summarize, check_trace
    from emberfleet.gates import PATTERNS, denylist, scan, main
    from emberfleet.scorecard import PetScorecard

attributes are resolved lazily so a checkout with only some modules still imports.
"""

_LAZY = {
    "EmberClient": "emberfleet.client",
    "PermanentError": "emberfleet.client",
    "jpeg_b64": "emberfleet.client",
    "img_part": "emberfleet.client",
    "parse_json": "emberfleet.client",
    "shard_items": "emberfleet.fleet",
    "make_batches": "emberfleet.fleet",
    "load_done": "emberfleet.fleet",
    "pending": "emberfleet.fleet",
    "ref_parts": "emberfleet.fleet",
    "photo_parts": "emberfleet.fleet",
    "match_rows": "emberfleet.fleet",
    "error_rows": "emberfleet.fleet",
    "run_batches": "emberfleet.fleet",
    "append_jsonl": "emberfleet.fleet",
    "summarize": "emberfleet.trace",
    "check_trace": "emberfleet.trace",
    "PATTERNS": "emberfleet.gates",
    "denylist": "emberfleet.gates",
    "scan": "emberfleet.gates",
    "PetScorecard": "emberfleet.scorecard",
}

__all__ = sorted(_LAZY)


def __getattr__(name):
    if name not in _LAZY:
        raise AttributeError(name)
    import importlib

    module = importlib.import_module(_LAZY[name])
    return getattr(module, name)
