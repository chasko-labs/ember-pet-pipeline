"""publish gate: scan a trace ledger for strings that must never be published.

the generic patterns in PATTERNS cover host paths, account-shaped digits, key shapes and camera-roll file names.
LEAK_DENYLIST_FILE may name a private file of extra regexes, one per line. blank lines and lines starting with # are
ignored, and each regex is matched case-insensitively. a denylist hit is reported by entry number, never by its text,
so the output of the gate never repeats a private name.

usage: python3 scripts/check_ledger.py [ledger.jsonl ...]   (default: trace/canonical/ember_calls.jsonl)
"""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LEDGER = "trace/canonical/ember_calls.jsonl"

# file-name shapes from camera rolls and trainer renders. the same shapes are the leak pattern in the source repo.
CAMERA_ROLL = r"IMG_|PXL_|\d{8,}_\d{10,}|_n_\d+"

PATTERNS = {
    "/home/": re.compile(r"/home/"),
    "/Users/": re.compile(r"/Users/"),
    # a 12-digit group is an account number unless it sits inside a word, a hyphenated id or a longer digit run
    "12-digit number": re.compile(r"(?<![\w-])\d{12}(?![\w-])"),
    # a key shape, except the fixture key used by the tests
    "sk- key": re.compile(r"\bsk-(?!EXAMPLE-not-a-key(?![A-Za-z0-9-]))[A-Za-z0-9]"),
    # "Bearer [REDACTED]" is what EmberClient.redact leaves behind, so it is allowed
    "Bearer": re.compile(r"Bearer(?! \[REDACTED\])", re.I),
    "camera-roll name": re.compile(CAMERA_ROLL),
}


def denylist(env=None):
    """{'denylist entry N': regex} from the file named by LEAK_DENYLIST_FILE, or {} when the variable is unset.
    a named file that does not exist raises OSError. an unreadable, non-utf-8 or invalid-regex file raises
    ValueError with the reason and, for a bad regex, only the entry number: the pattern text is private."""
    source = os.environ if env is None else env
    name = source.get("LEAK_DENYLIST_FILE")
    if not name:
        return {}
    try:
        lines = [line.strip() for line in Path(name).read_text(encoding="utf-8").splitlines()]
    except UnicodeDecodeError:
        raise ValueError("denylist is not utf-8 text") from None
    entries = [line for line in lines if line and not line.startswith("#")]
    out = {}
    for i, rx in enumerate(entries, 1):
        try:
            out[f"denylist entry {i}"] = re.compile(rx, re.I)
        except re.error:
            raise ValueError(f"denylist entry {i} is not a valid regex") from None
    return out


def scan(path, extra=None):
    """{pattern name: number of lines in path that match it}. extra replaces the denylist when given."""
    patterns = {**PATTERNS, **(denylist() if extra is None else extra)}
    hits = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        for name, rx in patterns.items():
            if rx.search(line):
                hits[name] = hits.get(name, 0) + 1
    return hits


def _label(path):
    """the path as printed: relative to the repo when it lives there"""
    try:
        return str(Path(path).resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def main(argv=None):
    """scan each path and print one line per file. returns 0 when every file is clean, 1 otherwise."""
    paths = list(argv) if argv else [str(ROOT / DEFAULT_LEDGER)]
    try:
        extra = denylist()
    except OSError as exc:
        # the message can carry the private path, so only the reason is printed
        print(f"FAIL denylist: cannot read ({exc.strerror})")
        return 1
    except ValueError as exc:
        print(f"FAIL {exc}")
        return 1
    if not extra:
        print("note: LEAK_DENYLIST_FILE is not set, only the generic patterns ran")
    total = len(PATTERNS) + len(extra)
    bad = 0
    for path in paths:
        label = _label(path)
        try:
            hits = scan(path, extra)
            lines = sum(1 for _ in Path(path).read_text(encoding="utf-8").splitlines())
        except OSError as exc:
            # the message can carry the path, so only the reason is printed
            print(f"FAIL {label}: cannot read ({exc.strerror})")
            bad += 1
            continue
        if hits:
            bad += 1
            print(f"FAIL {label}: " + ", ".join(f"{k} x{v}" for k, v in sorted(hits.items())))
        else:
            print(f"ok   {label}: {lines} lines, {total} patterns, 0 matches")
    return 1 if bad else 0
