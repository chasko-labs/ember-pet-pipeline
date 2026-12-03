"""offline fixtures: a fake Ember server on loopback, and a client pointed at it.

the fake records every request and replies from a queue. tests never touch the network.
the api key below is a fixture, not a secret.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from emberfleet.client import EmberClient

FIXTURE_KEY = "sk-EXAMPLE-not-a-key"


class FakeEmber:
    def __init__(self):
        self.requests = []
        self.replies = []
        self.status = 200

    def enqueue(self, payload, status=200):
        self.replies.append((payload, status))

    def handler(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "body": body,
                                       "auth": self.headers.get("Authorization")})
                payload, status = outer.replies.pop(0) if outer.replies else (
                    {"id": "chatcmpl-test", "model": "muse-ember-1.0",
                     "choices": [{"message": {"content": "[]"}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 10, "completion_tokens": 2,
                               "prompt_tokens_details": {"cached_tokens": 0}}}, 200)
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("x-ratelimit-remaining-requests", "59")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        return Handler


@pytest.fixture
def fake_ember():
    fake = FakeEmber()
    server = HTTPServer(("127.0.0.1", 0), fake.handler())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    fake.url = f"http://127.0.0.1:{server.server_port}/v1"
    yield fake
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture
def trace_path(tmp_path):
    return tmp_path / "trace.jsonl"


@pytest.fixture
def client(fake_ember, trace_path):
    return EmberClient(api_base=fake_ember.url, api_key=FIXTURE_KEY,
                       trace_path=trace_path, run_id="test-run", stage="test")
