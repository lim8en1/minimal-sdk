"""Run a real minimal-server against a scripted fake OpenAI-compatible provider.

Modelled on minimal's tests/plugin_matrix_test.py: a temp config dir seeded with
`cmake -P SeedConfig.cmake`, providers.json pointing at an HTTP server in this
process, and `minimal-server --listen <sock>`.

The provider answers from a queue: each entry is either a string (a text
reply) or a list of tool calls `[(name, arguments_dict), ...]`. An empty
queue answers "pong". Every request body is recorded in `requests`.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

DEFAULT_REPLY = "pong"


class FakeProvider:
    def __init__(self) -> None:
        self.script: deque[Any] = deque()
        self.requests: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_GET(self) -> None:
                self._json({"object": "list", "data": [{"id": "m", "object": "model"}]})

            def _json(self, doc: Any) -> None:
                body = json.dumps(doc).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                request = json.loads(self.rfile.read(length) or b"{}")
                with provider.lock:
                    provider.requests.append(request)
                    step = provider.script.popleft() if provider.script else DEFAULT_REPLY
                usage = {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6}
                if isinstance(step, str):
                    deltas = [{"role": "assistant", "content": step}]
                    finish = "stop"
                else:
                    calls = [{"index": i, "id": f"call_{len(provider.requests)}_{i}",
                              "type": "function",
                              "function": {"name": name, "arguments": json.dumps(args)}}
                             for i, (name, args) in enumerate(step)]
                    deltas = [{"role": "assistant", "content": None, "tool_calls": calls}]
                    finish = "tool_calls"
                if not request.get("stream"):
                    message = dict(deltas[0])
                    self._json({"id": "c1", "object": "chat.completion", "model": "m",
                                "choices": [{"index": 0, "message": message,
                                             "finish_reason": finish}], "usage": usage})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                chunks = [{"id": "c1", "object": "chat.completion.chunk", "model": "m",
                           "choices": [{"index": 0, "delta": d, "finish_reason": None}]}
                          for d in deltas]
                chunks.append({"id": "c1", "object": "chat.completion.chunk", "model": "m",
                               "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
                               "usage": usage})
                for chunk in chunks:
                    self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                self.wfile.write(b"data: [DONE]\n\n")

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.http.shutdown()


class Arena:
    """A temp config/data dir and (optionally) a running server."""

    def __init__(self, build: Path, provider: FakeProvider) -> None:
        self.build = build
        self.source = Path(os.environ.get("MINIMAL_SRC") or build.parent)
        self.server_bin = build / "src" / "server" / "minimal-server"
        self.provider = provider
        # Short root: macOS caps unix socket paths at 103 bytes.
        self.root = Path(tempfile.mkdtemp(prefix="msdk-it-", dir="/tmp")).resolve()
        self.config = self.root / "config"
        self.data = self.root / "data"
        self.socket = self.root / "s.sock"
        self.project = self.root / "project"
        self.project.mkdir()
        self.config.mkdir()
        self.env = dict(os.environ, MINIMAL_CONFIG_DIR=str(self.config),
                        MINIMAL_DATA_DIR=str(self.data),
                        XDG_STATE_HOME=str(self.root / "state"),
                        XDG_RUNTIME_DIR=str(self.root / "run"))
        subprocess.run(["cmake", f"-DMINIMAL_SEED_SOURCE={self.source / 'bundled'}",
                        f"-DMINIMAL_SEED_CONFIG_DIR={self.config}", "-P",
                        str(self.source / "cmake" / "SeedConfig.cmake")],
                       check=True, capture_output=True)
        self.write("providers.json", {"providers": {"local": {
            "backend": "openai", "url": f"http://127.0.0.1:{provider.port}/v1",
            "models": {"m": {}}}}})
        settings = json.loads((self.config / "settings.json").read_text())
        settings["default_model"] = "local/m"
        self.write("settings.json", settings)
        # cost-tracker fetches pricing at startup; keep it off the network.
        self.write("plugins.d/cost-tracker.json", {
            "rate_sources": [{"format": "litellm", "url": "http://127.0.0.1:9/x"}],
            "rates_fetch_timeout_ms": 200})
        self.process: subprocess.Popen[str] | None = None

    def write(self, name: str, doc: Any) -> None:
        path = self.config / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc) if not isinstance(doc, str) else doc)

    def start(self) -> None:
        self.process = subprocess.Popen(
            [str(self.server_bin), "--listen", str(self.socket)], env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.time() + 30
        while not self.socket.exists():
            if self.process.poll() is not None or time.time() > deadline:
                output = self.process.stdout.read() if self.process.stdout else ""
                raise RuntimeError(f"minimal-server did not start:\n{output}")
            time.sleep(0.05)

    def stop(self) -> str:
        output = ""
        if self.process is not None:
            self.process.send_signal(signal.SIGTERM)
            try:
                output, _ = self.process.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                self.process.kill()
                output, _ = self.process.communicate()
            self.process = None
        return output or ""

    def close(self) -> None:
        self.stop()
        shutil.rmtree(self.root, ignore_errors=True)
