"""scan a trace ledger for strings that must never be published. the rules live in emberfleet/gates.py.

exit 0 when every file is clean. exit 1 and the count per pattern when any line matches.
usage: python3 scripts/check_ledger.py [ledger.jsonl ...]   (default: trace/canonical/ember_calls.jsonl)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from emberfleet.gates import PATTERNS, denylist, main, scan  # noqa: E402,F401

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
