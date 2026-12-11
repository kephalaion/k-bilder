"""k-bilder upgrade --check: neueste Version über die Weiterleitung, ohne Netz."""

import email.message
import io
import json
import socket
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from k_bilder import cli, upgrade

BASE = upgrade.DEFAULT_RELEASE_URL


def headers(location=None):
    message = email.message.Message()
    if location is not None:
        message["Location"] = location
    return message


class FakeOpener:
    """Steht für den Opener von urllib; `outcome` ist eine Antwort oder eine Ausnahme."""

    def __init__(self, outcome):
        self.outcome = outcome
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append((request, timeout))
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def redirect(location, code=302, url=f"{BASE}/releases/latest"):
    return urllib.error.HTTPError(url, code, "Found", headers(location), io.BytesIO(b""))


@pytest.fixture
def opener(monkeypatch):
    def use(outcome):
        fake = FakeOpener(outcome)
        monkeypatch.setattr(upgrade, "_build_opener", lambda: fake)
        return fake

    return use


@pytest.fixture
def installed(monkeypatch):
    def use(version):
        monkeypatch.setattr(upgrade, "installed_version", lambda: version)

    return use


def check_json(capsys):
    code = cli.main(["upgrade", "--check", "--json"])
    out, err = capsys.readouterr()
    return code, (json.loads(out) if out else {}), err


# --- neueste Version -------------------------------------------------------


def test_redirect_to_tag_gives_version(opener):
    fake = opener(redirect(f"{BASE}/releases/tag/v0.3.1"))
    assert upgrade.latest_version() == "0.3.1"
    request, timeout = fake.requests[0]
    assert request.full_url == f"{BASE}/releases/latest"
    assert request.get_method() == "HEAD"
    assert timeout == 10


def test_relative_location_and_301(opener):
    opener(redirect("/kephalaion/k-bilder/releases/tag/v1.2.3", code=301))
    assert upgrade.latest_version() == "1.2.3"


def test_no_redirect_means_no_release(opener):
    opener(io.BytesIO(b"<html>"))
    with pytest.raises(upgrade.UpgradeError, match="Es gibt kein Release"):
        upgrade.latest_version()


def test_redirect_without_tag_means_no_release(opener):
    # So antwortet GitHub, wenn es noch kein Release gibt.
    opener(redirect(f"{BASE}/releases"))
    with pytest.raises(upgrade.UpgradeError, match="Es gibt kein Release"):
        upgrade.latest_version()


def test_redirect_without_location_means_no_release(opener):
    opener(redirect(None))
    with pytest.raises(upgrade.UpgradeError, match="Es gibt kein Release"):
        upgrade.latest_version()


def test_tag_that_is_no_version_is_rejected(opener):
    opener(redirect(f"{BASE}/releases/tag/nightly"))
    with pytest.raises(upgrade.UpgradeError, match="MAJOR.MINOR.PATCH"):
        upgrade.latest_version()


def test_http_error_names_status(opener):
    opener(redirect(None, code=404))
    with pytest.raises(upgrade.UpgradeError, match="HTTP 404"):
        upgrade.latest_version()


@pytest.mark.parametrize(
    "error, expected",
    [
        (urllib.error.URLError(socket.gaierror(-2, "x")), "lässt sich nicht auflösen"),
        (urllib.error.URLError(ConnectionRefusedError(111, "x")), "nicht erreichbar"),
        (urllib.error.URLError(TimeoutError()), "innerhalb von 10 s"),
        (TimeoutError("timed out"), "nicht innerhalb von 10 s geantwortet"),
        (ConnectionResetError(104, "reset"), "nicht erreichbar"),
    ],
)
def test_network_errors_and_timeout(opener, error, expected):
    opener(error)
    with pytest.raises(upgrade.UpgradeError, match=expected):
        upgrade.latest_version()


def test_release_url_from_environment(opener, monkeypatch):
    monkeypatch.setenv("K_BILDER_RELEASE_URL", "http://127.0.0.1:9/test/repo/")
    fake = opener(redirect("http://127.0.0.1:9/test/repo/releases/tag/v2.0.0"))
    assert upgrade.latest_version() == "2.0.0"
    assert fake.requests[0][0].full_url == "http://127.0.0.1:9/test/repo/releases/latest"
    assert upgrade.archive_url("2.0.0") == (
        "http://127.0.0.1:9/test/repo/archive/refs/tags/v2.0.0.tar.gz"
    )


def test_release_url_must_be_http(monkeypatch):
    monkeypatch.setenv("K_BILDER_RELEASE_URL", "file:///etc")
    with pytest.raises(upgrade.UpgradeError, match="K_BILDER_RELEASE_URL"):
        upgrade.release_url()


def test_archive_url_default():
    assert upgrade.archive_url("0.2.0") == (
        "https://github.com/kephalaion/k-bilder/archive/refs/tags/v0.2.0.tar.gz"
    )


def test_redirect_is_not_followed_by_real_urllib(monkeypatch):
    """Der echte Opener gegen einen lokalen Server: Die Weiterleitung kommt als Fehler an."""
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            calls.append(self.path)
            if self.path == "/repo/releases/latest":
                self.send_response(302)
                self.send_header("Location", "/repo/releases/tag/v0.4.0")
            else:
                self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}/repo"
        assert upgrade.latest_version(base) == "0.4.0"
    finally:
        server.shutdown()
        server.server_close()
    assert calls == ["/repo/releases/latest"]


# --- Versionen vergleichen -------------------------------------------------


def test_parse_version():
    assert upgrade.parse_version("0.10.0") == (0, 10, 0)
    assert upgrade.parse_version("0+unbekannt") is None
    assert upgrade.parse_version("1.2") is None


@pytest.mark.parametrize(
    "have, latest, available",
    [
        ("0.9.0", "0.10.0", True),
        ("0.10.0", "0.9.0", False),
        ("0.2.0", "0.2.0", False),
        ("0.2.0", "0.2.1", True),
        ("1.0.0", "0.99.99", False),
    ],
)
def test_compare_numerically(opener, installed, have, latest, available):
    installed(have)
    opener(redirect(f"{BASE}/releases/tag/v{latest}"))
    result = upgrade.check()
    assert result.upgrade_available is available
    assert not result.installed_unreadable


# --- k-bilder upgrade --check ----------------------------------------------


def test_check_json_current(opener, installed, capsys):
    installed("0.2.0")
    opener(redirect(f"{BASE}/releases/tag/v0.2.0"))
    code, data, err = check_json(capsys)
    assert code == 0
    assert data == {"installiert": "0.2.0", "neueste": "0.2.0", "upgrade_verfuegbar": False}
    assert err == ""


def test_check_json_upgrade_available(opener, installed, capsys):
    installed("0.9.0")
    opener(redirect(f"{BASE}/releases/tag/v0.10.0"))
    code, data, err = check_json(capsys)
    assert code == 10
    assert data == {"installiert": "0.9.0", "neueste": "0.10.0", "upgrade_verfuegbar": True}
    assert err == ""


def test_check_json_failure(opener, installed, capsys):
    installed("0.2.0")
    opener(redirect(f"{BASE}/releases"))
    code, data, err = check_json(capsys)
    assert code == 1
    assert data["installiert"] == "0.2.0"
    assert data["neueste"] is None
    assert data["upgrade_verfuegbar"] is None
    assert "Es gibt kein Release" in data["fehler"]
    assert err.startswith("k-bilder: Die Prüfung auf ein neueres Release ist gescheitert:")
    assert err.count("\n") == 1


def test_check_unreadable_installed_version(opener, installed, capsys):
    installed("0+unbekannt")
    opener(redirect(f"{BASE}/releases/tag/v0.2.0"))
    code, data, err = check_json(capsys)
    assert code == 10
    assert data == {
        "installiert": "0+unbekannt",
        "neueste": "0.2.0",
        "upgrade_verfuegbar": True,
    }
    assert "Hinweis: Die installierte Version ist nicht lesbar (0+unbekannt)" in err


def test_check_text_current(opener, installed, capsys):
    installed("0.2.0")
    opener(redirect(f"{BASE}/releases/tag/v0.2.0"))
    assert cli.main(["upgrade", "--check"]) == 0
    out = capsys.readouterr().out
    assert out == "k-bilder 0.2.0 ist aktuell (neuestes Release 0.2.0).\n"


def test_check_text_upgrade_available(opener, installed, capsys):
    installed("0.2.0")
    opener(redirect(f"{BASE}/releases/tag/v0.3.0"))
    assert cli.main(["upgrade", "--check"]) == 10
    out = capsys.readouterr().out
    assert out.startswith("Upgrade verfügbar: k-bilder 0.2.0 ist installiert, 0.3.0")
    assert out.count("\n") == 1


def test_check_text_failure(opener, capsys):
    opener(urllib.error.URLError(TimeoutError()))
    assert cli.main(["upgrade", "--check"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert "keine Antwort innerhalb von 10 s" in err


def test_json_without_check_is_input_error(capsys):
    assert cli.main(["upgrade", "--json"]) == 1
    assert "--json gilt nur zusammen mit --check" in capsys.readouterr().err


def test_upgrade_help_is_german(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["upgrade", "--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert out.startswith("Aufruf: k-bilder upgrade")
    assert "--check" in out


# --- k-bilder upgrade (installieren) ---------------------------------------


class FakeProcesses:
    """Steht für subprocess.run im Modul upgrade und protokolliert jeden Aufruf."""

    def __init__(self, tool_dir, bin_dir):
        self.tool_dir = str(tool_dir)
        self.bin_dir = str(bin_dir)
        self.calls = []
        self.fail = {}  # erstes Wort nach dem Programm -> (Exit-Code, stderr)

    def run(self, argv, **kwargs):
        import subprocess

        self.calls.append({"argv": list(argv), **kwargs})
        tail = argv[1:]
        key = " ".join(tail[:2])
        if key in self.fail:
            code, err = self.fail[key]
            return subprocess.CompletedProcess(argv, code, "", err)
        if tail == ["tool", "dir"]:
            return subprocess.CompletedProcess(argv, 0, self.tool_dir + "\n", "")
        if tail == ["tool", "dir", "--bin"]:
            return subprocess.CompletedProcess(argv, 0, self.bin_dir + "\n", "")
        if tail[:2] == ["tool", "install"]:
            return subprocess.CompletedProcess(argv, 0, "", "Installed 1 executable: k-bilder\n")
        if tail == ["skill", "install"]:
            out = "Skill installiert: /home/x/.claude/skills/k-bilder/SKILL.md (k-bilder 0.3.0)\n"
            return subprocess.CompletedProcess(argv, 0, out, "")
        raise AssertionError(f"unerwarteter Aufruf: {argv}")


@pytest.fixture
def uv_tool(tmp_path, monkeypatch, installed, opener):
    """Ein k-bilder 0.2.0, das als uv-Tool läuft; das neueste Release ist 0.3.0."""
    tool_dir = tmp_path / "uv-tools"
    prefix = tool_dir / "k-bilder"
    prefix.mkdir(parents=True)
    bin_dir = tmp_path / "uv-bin"
    fake = FakeProcesses(tool_dir, bin_dir)
    monkeypatch.setattr(upgrade.subprocess, "run", fake.run)
    monkeypatch.setattr(upgrade.shutil, "which", lambda name: "/opt/uv/bin/uv" if name == "uv" else None)
    monkeypatch.setattr(upgrade.sys, "prefix", str(prefix))
    installed("0.2.0")
    opener(redirect(f"{BASE}/releases/tag/v0.3.0"))
    return fake


def test_upgrade_installs_then_writes_skill(uv_tool, capsys):
    assert cli.main(["upgrade"]) == 0
    argvs = [call["argv"] for call in uv_tool.calls]
    assert argvs == [
        ["/opt/uv/bin/uv", "tool", "dir"],
        [
            "/opt/uv/bin/uv",
            "tool",
            "install",
            "--force",
            "https://github.com/kephalaion/k-bilder/archive/refs/tags/v0.3.0.tar.gz",
        ],
        ["/opt/uv/bin/uv", "tool", "dir", "--bin"],
        [f"{uv_tool.bin_dir}/k-bilder", "skill", "install"],
    ]
    # Ohne Shell: eine Liste als Befehl, kein shell=True.
    assert all(not call.get("shell") for call in uv_tool.calls)
    out, err = capsys.readouterr()
    assert "Installiere k-bilder 0.3.0 (bisher 0.2.0)" in out
    assert "k-bilder 0.3.0 ist installiert. Skill installiert:" in out
    assert err == ""


def test_skill_comes_from_uv_bin_not_from_path(uv_tool, monkeypatch):
    # Selbst wenn der PATH ein anderes k-bilder kennt, zählt nur uv tool dir --bin.
    monkeypatch.setattr(
        upgrade.shutil,
        "which",
        lambda name: {"uv": "/opt/uv/bin/uv", "k-bilder": "/usr/local/bin/k-bilder"}.get(name),
    )
    assert cli.main(["upgrade"]) == 0
    skill_call = uv_tool.calls[-1]["argv"]
    assert skill_call[0] == f"{uv_tool.bin_dir}/k-bilder"
    assert "/usr/local/bin/k-bilder" not in [call["argv"][0] for call in uv_tool.calls]


def test_upgrade_without_uv(uv_tool, monkeypatch, capsys):
    monkeypatch.setattr(upgrade.shutil, "which", lambda name: None)
    assert cli.main(["upgrade"]) == 1
    err = capsys.readouterr().err
    assert "uv fehlt im PATH" in err
    assert upgrade.INSTALL_LINE in err
    assert uv_tool.calls == []


def test_not_a_uv_tool_install_installs_nothing(uv_tool, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(upgrade.sys, "prefix", str(tmp_path / "work" / ".venv"))
    assert cli.main(["upgrade"]) == 1
    err = capsys.readouterr().err
    assert "keine uv-Tool-Installation" in err
    assert "zweite Installation" in err
    assert "git pull und make install" in err
    assert upgrade.INSTALL_LINE in err
    assert [call["argv"][1:] for call in uv_tool.calls] == [["tool", "dir"]]


def test_prefix_through_symlink_counts_as_uv_tool(uv_tool, tmp_path, monkeypatch):
    link = tmp_path / "link-to-tools"
    link.symlink_to(tmp_path / "uv-tools")
    monkeypatch.setattr(upgrade.sys, "prefix", str(link / "k-bilder"))
    assert cli.main(["upgrade"]) == 0


def test_already_current(uv_tool, opener, capsys):
    opener(redirect(f"{BASE}/releases/tag/v0.2.0"))
    assert cli.main(["upgrade"]) == 0
    out = capsys.readouterr().out
    assert out == "k-bilder 0.2.0 ist aktuell (neuestes Release 0.2.0); nichts zu tun.\n"
    assert [call["argv"][1:] for call in uv_tool.calls] == [["tool", "dir"]]


def test_uv_install_fails_with_last_stderr_line(uv_tool, capsys):
    uv_tool.fail["tool install"] = (2, "Resolving…\nerror: Failed to download archive\n")
    assert cli.main(["upgrade"]) == 1
    err = capsys.readouterr().err
    assert "uv tool install --force" in err
    assert "(Exit-Code 2): error: Failed to download archive" in err
    assert err.count("\n") == 1
    assert not any(call["argv"][1:] == ["skill", "install"] for call in uv_tool.calls)


def test_skill_install_fails(uv_tool, capsys):
    uv_tool.fail["skill install"] = (1, "k-bilder: Der Skill ließ sich nicht schreiben\n")
    assert cli.main(["upgrade"]) == 1
    err = capsys.readouterr().err
    assert "k-bilder 0.3.0 ist installiert, aber der Skill ließ sich nicht schreiben" in err
    assert "Der Skill ließ sich nicht schreiben" in err


def test_new_program_missing(uv_tool, monkeypatch, capsys):
    original = uv_tool.run

    def run(argv, **kwargs):
        if argv[1:] == ["skill", "install"]:
            raise FileNotFoundError(2, "No such file")
        return original(argv, **kwargs)

    monkeypatch.setattr(upgrade.subprocess, "run", run)
    assert cli.main(["upgrade"]) == 1
    err = capsys.readouterr().err
    assert "ließ sich nicht starten (nicht vorhanden)" in err
    assert "skill install" in err


def test_release_lookup_fails_during_upgrade(uv_tool, opener, capsys):
    opener(urllib.error.URLError(TimeoutError()))
    assert cli.main(["upgrade"]) == 1
    assert "keine Antwort innerhalb von 10 s" in capsys.readouterr().err
    assert not any(call["argv"][1:3] == ["tool", "install"] for call in uv_tool.calls)
