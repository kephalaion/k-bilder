"""gen und edit gegen einen lokalen Server statt eines Mocks.

Hier läuft das echte SDK: Es baut die Anfrage (JSON bzw. multipart) und liest
die Antwort. So fällt auf, wenn k-bilder dem SDK Werte in einer Form gibt, die
es zwar annimmt, aber anders sendet als gedacht.
"""

import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from k_bilder import cli

from conftest import REAL_USAGE, make_image

KEY = "sk-test-LOKAL-0123456789"


@pytest.fixture
def server(monkeypatch):
    requests = []
    picture = make_image("PNG", size=(64, 64), transparent=True)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            requests.append(
                {
                    "path": self.path,
                    "type": self.headers.get("Content-Type", ""),
                    "auth": self.headers.get("Authorization", ""),
                    "body": body,
                }
            )
            answer = json.dumps(
                {
                    "created": 1,
                    "data": [{"b64_json": base64.b64encode(picture).decode()}],
                    "usage": REAL_USAGE,
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, format, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{httpd.server_address[1]}/v1")
    try:
        yield requests
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_gen_sends_json_with_all_parameters(server, tmp_path, capsys):
    assert cli.main(["gen", "-o", "a.webp", "--prompt", "Test", "--transparent", "-n", "1"]) == 0
    request = server[0]
    assert request["path"] == "/v1/images/generations"
    assert request["auth"] == f"Bearer {KEY}"
    assert json.loads(request["body"]) == {
        "model": "gpt-image-2.6-sunburst",
        "prompt": "Test",
        "size": "auto",
        "quality": "high",
        "output_format": "webp",
        "output_compression": 80,
        "background": "transparent",
        "n": 1,
    }
    assert (tmp_path / "work" / "a.webp").exists()
    out = capsys.readouterr().out
    assert KEY not in out


def test_edit_sends_multipart_with_images_and_mask(server, tmp_path):
    work = tmp_path / "work"
    (work / "a.png").write_bytes(make_image("PNG", size=(40, 30)))
    (work / "b.jpg").write_bytes(make_image("JPEG", size=(20, 20)))
    (work / "m.png").write_bytes(make_image("PNG", size=(40, 30), transparent=True))
    argv = ["edit", "-o", "neu.png", "--prompt", "Test", "--image", "a.png", "--image", "b.jpg"]
    assert cli.main([*argv, "--mask", "m.png"]) == 0
    request = server[0]
    assert request["path"] == "/v1/images/edits"
    assert request["type"].startswith("multipart/form-data")
    parts = re.findall(rb'name="([^"]+)"(?:; filename="([^"]+)")?', request["body"])
    files = [(name, filename) for name, filename in parts if filename]
    assert files == [
        (b"image[]", b"bild-1.png"),
        (b"image[]", b"bild-2.jpg"),
        (b"mask", b"maske.png"),
    ]
    fields = {name for name, filename in parts if not filename}
    assert fields == {b"prompt", b"model", b"n", b"output_format", b"quality", b"size"}
    assert (work / "neu.png").exists()


def test_sticker_asks_for_png_and_writes_webp(server, tmp_path):
    assert cli.main(["sticker", "-o", "s.webp", "--prompt", "Test"]) == 0
    body = json.loads(server[0]["body"])
    assert body["output_format"] == "png"
    assert body["background"] == "transparent"
    assert body["size"] == "1024x1024"
    assert "output_compression" not in body
    assert (tmp_path / "work" / "s.webp").read_bytes()[8:12] == b"WEBP"
