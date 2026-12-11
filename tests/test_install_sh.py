"""install.sh mit Fake-curl, Fake-uv und Fake-k-bilder, ohne Netz.

HOME, die XDG-Verzeichnisse und der PATH zeigen in ein temporäres Verzeichnis;
der PATH besteht nur aus dem Fake-Verzeichnis vor /usr/bin:/bin. So schreibt der
Test nichts in das echte ~/.local/bin, nach ~/.claude/skills oder in Shell-Profile.
"""

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "install.sh"
BASE = "https://github.com/kephalaion/k-bilder"

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="kein sh")

# Fake-curl: -I auf releases/latest liefert Kopfzeilen nach FAKE_LATEST (leer: keine
# Weiterleitung); -o lädt den uv-Installer, der ein Fake-uv anlegt.
FAKE_CURL = r"""#!/bin/sh
echo "curl $*" >> "$FAKE_LOG"
out=""
head=no
url=""
while [ $# -gt 0 ]; do
    case $1 in
        -o) out=$2; shift ;;
        -*I*) head=yes ;;
        -*) ;;
        *) url=$1 ;;
    esac
    shift
done
if [ "$head" = yes ]; then
    printf 'HTTP/2 302\r\n'
    if [ -n "${FAKE_LATEST:-}" ]; then
        printf 'location: %s\r\n' "$FAKE_LATEST"
    fi
    printf '\r\n'
    exit 0
fi
case $url in
    https://astral.sh/uv/install.sh)
        cat > "$out" <<'EOS'
#!/bin/sh
echo "uv-installer $*" >> "$FAKE_LOG"
dir=${XDG_BIN_HOME:-$HOME/.local/bin}
mkdir -p "$dir"
cp "$FAKE_UV_SOURCE" "$dir/uv"
chmod +x "$dir/uv"
echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.profile"
EOS
        ;;
    *) echo "unerwartete URL $url" >&2; exit 22 ;;
esac
"""

# Fake-uv: tool dir --bin nennt ein Verzeichnis unter HOME, das nicht im PATH liegt;
# tool install legt dort ein Fake-k-bilder in der Version aus der Archiv-URL an.
FAKE_UV = r"""#!/bin/sh
echo "uv $*" >> "$FAKE_LOG"
bin="$HOME/uv-tools-bin"
case "$1 $2" in
    "tool dir")
        if [ "${3:-}" = --bin ]; then echo "$bin"; else echo "$HOME/uv-tools"; fi ;;
    "tool install")
        url=$4
        version=${url##*/v}
        version=${version%.tar.gz}
        mkdir -p "$bin"
        cat > "$bin/k-bilder" <<EOS
#!/bin/sh
echo "tool-k-bilder \$*" >> "\$FAKE_LOG"
case "\$1" in
    --version) echo "k-bilder $version" ;;
    skill)
        mkdir -p "\$HOME/.claude/skills/k-bilder"
        echo "<!-- k-bilder $version -->" > "\$HOME/.claude/skills/k-bilder/SKILL.md"
        echo "Skill installiert: \$HOME/.claude/skills/k-bilder/SKILL.md (k-bilder $version)" ;;
esac
EOS
        chmod +x "$bin/k-bilder" ;;
    *) echo "unerwartet: $*" >&2; exit 2 ;;
esac
"""

# Ein anderes k-bilder im PATH; install.sh darf es nicht aufrufen.
FAKE_PATH_K_BILDER = r"""#!/bin/sh
echo "path-k-bilder $*" >> "$FAKE_LOG"
"""


def write_executable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@pytest.fixture
def sandbox(tmp_path):
    home = tmp_path / "home"
    fake_bin = tmp_path / "fake-bin"
    sources = tmp_path / "sources"
    for directory in (home, fake_bin, sources):
        directory.mkdir(exist_ok=True)
    write_executable(fake_bin / "curl", FAKE_CURL)
    write_executable(sources / "uv", FAKE_UV)
    log = tmp_path / "calls.log"
    log.touch()
    env = {
        "HOME": str(home),
        "XDG_BIN_HOME": str(home / "xdg-bin"),
        "XDG_DATA_HOME": str(home / "xdg-data"),
        "XDG_CONFIG_HOME": str(home / "xdg-config"),
        "XDG_CACHE_HOME": str(home / "xdg-cache"),
        "PATH": f"{fake_bin}:/usr/bin:/bin",
        "FAKE_LOG": str(log),
        "FAKE_UV_SOURCE": str(sources / "uv"),
        "FAKE_LATEST": f"{BASE}/releases/tag/v0.3.0",
        "LANG": "C.UTF-8",
    }

    class Sandbox:
        def __init__(self):
            self.home = home
            self.fake_bin = fake_bin
            self.env = env
            self.tool_bin = home / "uv-tools-bin"

        def with_uv(self):
            shutil.copy(sources / "uv", fake_bin / "uv")
            return self

        def run(self, **extra):
            result = subprocess.run(
                ["sh", str(SCRIPT)],
                env={**env, **extra},
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            return result

        def calls(self):
            return log.read_text(encoding="utf-8").splitlines()

    return Sandbox()


def test_script_is_executable_and_parses():
    assert os.access(SCRIPT, os.X_OK)
    assert subprocess.run(["sh", "-n", str(SCRIPT)], check=False).returncode == 0


def test_installs_latest_release(sandbox):
    sandbox.with_uv()
    result = sandbox.run()
    assert result.returncode == 0, result.stderr
    calls = sandbox.calls()
    assert f"curl -sSI --max-time 10 {BASE}/releases/latest" in calls
    assert f"uv tool install --force {BASE}/archive/refs/tags/v0.3.0.tar.gz" in calls
    # Der Skill kommt aus dem Pfad von uv tool dir --bin, nicht aus dem PATH.
    assert "tool-k-bilder skill install" in calls
    assert calls.index(f"uv tool install --force {BASE}/archive/refs/tags/v0.3.0.tar.gz") < (
        calls.index("tool-k-bilder skill install")
    )
    skill = sandbox.home / ".claude" / "skills" / "k-bilder" / "SKILL.md"
    assert skill.read_text().strip() == "<!-- k-bilder 0.3.0 -->"
    out = result.stdout
    assert f"Fertig: k-bilder 0.3.0 unter {sandbox.tool_bin}/k-bilder" in out
    # uv war schon da, sein bin-Verzeichnis ist nicht im PATH: Hinweis auf update-shell.
    assert f"{sandbox.tool_bin} ist nicht im PATH; uv tool update-shell" in out
    assert "OPENAI_API_KEY" in out
    assert not any(line.startswith("uv-installer") for line in calls)


def test_other_k_bilder_in_path_is_named_not_called(sandbox):
    sandbox.with_uv()
    write_executable(sandbox.fake_bin / "k-bilder", FAKE_PATH_K_BILDER)
    result = sandbox.run()
    assert result.returncode == 0, result.stderr
    assert not any(line.startswith("path-k-bilder") for line in sandbox.calls())
    assert (
        f"k-bilder im PATH ist {sandbox.fake_bin}/k-bilder, nicht das eben installierte "
        f"{sandbox.tool_bin}/k-bilder" in result.stdout
    )


def test_no_path_hint_when_bin_is_in_path(sandbox):
    sandbox.with_uv()
    sandbox.tool_bin.mkdir()
    result = sandbox.run(PATH=f"{sandbox.fake_bin}:{sandbox.tool_bin}:/usr/bin:/bin")
    assert result.returncode == 0, result.stderr
    assert "Hinweis" not in result.stdout


def test_version_can_be_forced(sandbox):
    sandbox.with_uv()
    result = sandbox.run(K_BILDER_VERSION="v0.2.5")
    assert result.returncode == 0, result.stderr
    calls = sandbox.calls()
    assert f"uv tool install --force {BASE}/archive/refs/tags/v0.2.5.tar.gz" in calls
    assert not any(" -sSI " in line for line in calls)


def test_bad_forced_version(sandbox):
    sandbox.with_uv()
    result = sandbox.run(K_BILDER_VERSION="latest")
    assert result.returncode == 1
    assert "K_BILDER_VERSION ist keine Version" in result.stderr
    assert not any(line.startswith("uv tool install") for line in sandbox.calls())


def test_release_url_from_environment(sandbox):
    sandbox.with_uv()
    base = "http://127.0.0.1:9/test/repo"
    result = sandbox.run(
        K_BILDER_RELEASE_URL=base + "/", FAKE_LATEST=f"{base}/releases/tag/v1.0.0"
    )
    assert result.returncode == 0, result.stderr
    calls = sandbox.calls()
    assert f"curl -sSI --max-time 10 {base}/releases/latest" in calls
    assert f"uv tool install --force {base}/archive/refs/tags/v1.0.0.tar.gz" in calls


@pytest.mark.parametrize("latest", ["", f"{BASE}/releases", f"{BASE}/releases/tag/nightly"])
def test_no_release_stops_before_installing(sandbox, latest):
    sandbox.with_uv()
    result = sandbox.run(FAKE_LATEST=latest)
    assert result.returncode == 1
    assert "k-bilder-install:" in result.stderr
    assert not any(line.startswith("uv tool install") for line in sandbox.calls())


def test_second_run_gives_same_result(sandbox):
    sandbox.with_uv()
    first = sandbox.run()
    second = sandbox.run()
    assert first.returncode == second.returncode == 0
    assert first.stdout == second.stdout
    skill = sandbox.home / ".claude" / "skills" / "k-bilder" / "SKILL.md"
    assert skill.read_text().strip() == "<!-- k-bilder 0.3.0 -->"


@pytest.mark.skipif(
    any(Path(d, "uv").exists() for d in ("/usr/bin", "/bin")),
    reason="ein echtes uv in /usr/bin oder /bin verdeckt das fehlende uv",
)
def test_missing_uv_runs_installer(sandbox):
    result = sandbox.run()
    assert result.returncode == 0, result.stderr
    calls = sandbox.calls()
    assert "curl -LsSf -o" in " ".join(calls)
    assert any(line.startswith("uv-installer") for line in calls)
    # Der Installer legt uv nach XDG_BIN_HOME; das Skript nimmt es in den PATH.
    assert (sandbox.home / "xdg-bin" / "uv").exists()
    assert f"uv tool install --force {BASE}/archive/refs/tags/v0.3.0.tar.gz" in calls
    assert "der uv-Installer hat es in die Shell-Profile eingetragen" in result.stdout
