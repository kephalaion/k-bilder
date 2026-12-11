"""`k-bilder upgrade`: neuestes Release finden, vergleichen und installieren.

Installiert wird immer ein Release, nie ein Stand von `main`. Die neueste
Version kommt nicht aus der GitHub-API (deren Abfragelimit ohne Anmeldung ist
niedrig), sondern aus der Weiterleitung von `<repo>/releases/latest` auf
`<repo>/releases/tag/v<version>`; der Weiterleitung selbst wird nicht gefolgt.
Installationsquelle ist das Quellarchiv des Tags, das `uv tool install` baut.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .errors import KBilderError, one_line, os_reason

DEFAULT_RELEASE_URL = "https://github.com/kephalaion/k-bilder"
RELEASE_URL_ENV = "K_BILDER_RELEASE_URL"
TIMEOUT_SECONDS = 10
INSTALL_LINE = (
    "curl -LsSf https://github.com/kephalaion/k-bilder/releases/latest/download/install.sh | sh"
)
UNKNOWN_VERSION = "0+unbekannt"

_REDIRECT_CODES = (301, 302, 303, 307, 308)
_TAG_PATH = re.compile(r"/releases/tag/v(\d+\.\d+\.\d+)/?$")


class UpgradeError(KBilderError):
    """Prüfung oder Installation eines Release ist gescheitert (Exit-Code 1)."""


@dataclass(frozen=True)
class Check:
    installed: str
    latest: str
    upgrade_available: bool
    # Die installierte Version ließ sich nicht lesen; dann gilt ein Upgrade als verfügbar.
    installed_unreadable: bool


def release_url() -> str:
    """Basis-URL des Repos; für Tests über K_BILDER_RELEASE_URL überschreibbar."""
    url = os.environ.get(RELEASE_URL_ENV, "").strip() or DEFAULT_RELEASE_URL
    if not url.startswith(("https://", "http://")):
        raise UpgradeError(
            f"{RELEASE_URL_ENV} ist keine Adresse mit http:// oder https://."
        )
    return url.rstrip("/")


def archive_url(version: str, base: str | None = None) -> str:
    """Quellarchiv des Tags v<version>, aus dem `uv tool install` das Paket baut."""
    return f"{base or release_url()}/archive/refs/tags/v{version}.tar.gz"


def parse_version(text: str) -> tuple[int, ...] | None:
    """MAJOR.MINOR.PATCH als Zahlen; None, wenn der Text keine solche Version ist."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", text):
        return None
    return tuple(int(part) for part in text.split("."))


def installed_version() -> str:
    from . import __version__

    return __version__


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Folgt keiner Weiterleitung: Die 3xx-Antwort kommt als HTTPError zurück."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        return None


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirect())


def latest_version(base: str | None = None) -> str:
    """Die Version des neuesten Release, aus dem Location-Header der Weiterleitung."""
    base = base or release_url()
    url = f"{base}/releases/latest"
    request = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": f"k-bilder/{installed_version()}"},
    )
    location = None
    try:
        with _build_opener().open(request, timeout=TIMEOUT_SECONDS):
            pass  # 2xx: keine Weiterleitung, also kein Release
    except urllib.error.HTTPError as exc:
        try:
            if exc.code not in _REDIRECT_CODES:
                raise UpgradeError(f"{url} antwortet mit HTTP {exc.code}.") from None
            location = exc.headers.get("Location") if exc.headers is not None else None
        finally:
            exc.close()
    except urllib.error.URLError as exc:
        raise UpgradeError(f"{url} ist nicht erreichbar: {_reason(exc.reason)}.") from None
    except (TimeoutError, socket.timeout):
        raise UpgradeError(
            f"{url} hat nicht innerhalb von {TIMEOUT_SECONDS} s geantwortet."
        ) from None
    except OSError as exc:
        raise UpgradeError(f"{url} ist nicht erreichbar: {os_reason(exc)}.") from None
    except ValueError:
        raise UpgradeError(f"{url} ist keine gültige Adresse.") from None
    except Exception as exc:  # http.client.HTTPException und Verwandte
        raise UpgradeError(
            f"{url} hat keine verwertbare Antwort geliefert ({type(exc).__name__})."
        ) from None

    if not location:
        raise UpgradeError(f"Es gibt kein Release: {url} leitet nicht auf einen Tag weiter.")
    match = _TAG_PATH.search(urllib.parse.urlsplit(location).path)
    if match is None:
        raise UpgradeError(
            f"Es gibt kein Release: {url} leitet nicht auf einen Tag v<MAJOR.MINOR.PATCH> "
            "weiter."
        )
    return match.group(1)


def _reason(reason: object) -> str:
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return f"keine Antwort innerhalb von {TIMEOUT_SECONDS} s"
    if isinstance(reason, socket.gaierror):
        return "der Name lässt sich nicht auflösen"
    if isinstance(reason, OSError):
        return os_reason(reason)
    return type(reason).__name__


def check(base: str | None = None) -> Check:
    """Vergleicht die installierte Version mit der des neuesten Release."""
    latest = latest_version(base)
    installed = installed_version()
    have = parse_version(installed)
    if have is None:
        return Check(installed, latest, upgrade_available=True, installed_unreadable=True)
    want = parse_version(latest)
    assert want is not None  # latest_version liefert nur MAJOR.MINOR.PATCH
    return Check(installed, latest, upgrade_available=want > have, installed_unreadable=False)


# --- Installieren ----------------------------------------------------------


def find_uv() -> str:
    uv = shutil.which("uv")
    if uv is None:
        raise UpgradeError(
            f"uv fehlt im PATH; k-bilder samt uv installiert die Installationszeile: {INSTALL_LINE}"
        )
    return uv


def _run_uv(uv: str, *args: str) -> str:
    """Ruft uv ohne Shell auf und gibt stdout zurück; scheitert es, die letzte Zeile von stderr."""
    try:
        done = subprocess.run(
            [uv, *args], capture_output=True, text=True, errors="replace", check=False
        )
    except OSError as exc:
        raise UpgradeError(f"uv ließ sich nicht starten: {os_reason(exc)}") from None
    if done.returncode != 0:
        raise UpgradeError(
            f"uv {' '.join(args)} ist gescheitert (Exit-Code {done.returncode}): "
            f"{_last_line(done.stderr)}"
        )
    return done.stdout


def _last_line(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    return one_line(lines[-1]) if lines else "ohne Meldung"


def _single_path(output: str, what: str) -> Path:
    text = output.strip()
    if not text or "\n" in text:
        raise UpgradeError(f"uv {what} hat kein Verzeichnis genannt.")
    return Path(text)


def ensure_uv_tool_install(uv: str) -> None:
    """Bricht ab, wenn das laufende k-bilder keine uv-Tool-Installation ist.

    Sonst legte `uv tool install` eine zweite Installation neben die laufende
    (Entwicklungs-venv, pipx, anderes Python), und welche gilt, entschiede der PATH.
    """
    tool_dir = _single_path(_run_uv(uv, "tool", "dir"), "tool dir").resolve()
    prefix = Path(sys.prefix).resolve()
    if not prefix.is_relative_to(tool_dir):
        raise UpgradeError(
            f"Dieses k-bilder ist keine uv-Tool-Installation (läuft aus {prefix}, nicht unter "
            f"{tool_dir}); ein Upgrade legte eine zweite Installation daneben. In der "
            f"Entwicklung: git pull und make install; sonst die Installationszeile: "
            f"{INSTALL_LINE}"
        )


def install(version: str, uv: str, base: str | None = None) -> str:
    """Installiert v<version> mit uv und schreibt den Skill aus der neuen Version.

    Den Skill schreibt das neu installierte k-bilder als eigener Prozess, nicht
    dieser alte. Sein Pfad kommt aus `uv tool dir --bin`, nicht aus dem PATH,
    der auf ein anderes k-bilder zeigen kann. Gibt die Meldung von `skill install` zurück.
    """
    _run_uv(uv, "tool", "install", "--force", archive_url(version, base))
    bin_dir = _single_path(_run_uv(uv, "tool", "dir", "--bin"), "tool dir --bin")
    program = str(bin_dir / "k-bilder")
    try:
        done = subprocess.run(
            [program, "skill", "install"],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise UpgradeError(
            f"k-bilder {version} ist installiert, aber {program} ließ sich nicht starten "
            f"({os_reason(exc)}); den Skill schreibt: {program} skill install"
        ) from None
    if done.returncode != 0:
        raise UpgradeError(
            f"k-bilder {version} ist installiert, aber der Skill ließ sich nicht schreiben "
            f"(Exit-Code {done.returncode}): {_last_line(done.stderr)}"
        )
    return _last_line(done.stdout)
