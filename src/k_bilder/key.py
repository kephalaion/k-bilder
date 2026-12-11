"""Key-Kette: Woher der API-Key kommt. Der erste Treffer gewinnt.

1. Umgebungsvariable OPENAI_API_KEY
2. OPENAI_API_KEY aus einer .env im Arbeitsverzeichnis
3. key_command aus der Konfiguration

Der Key steht nie in einer Meldung. Deshalb nennen die Fehler hier weder die
Ausgabe des Kommandos noch den Inhalt der .env.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Mapping

from .config import Config
from .errors import KeyNotFoundError, os_reason

ENV_KEY = "OPENAI_API_KEY"
KEY_COMMAND_TIMEOUT_S = 30

# U+FEFF ist das BOM, das Windows-Programme und -Editoren vor ihre Ausgabe
# setzen. Es ist kein Leerraum, strip() lässt es also stehen; in einem Key kommt
# es nie vor. Deshalb wird es aus jeder Quelle entfernt, wo immer es steht.
_BOM = "\ufeff"
# Kommentar hinter einem Wert ohne Anführungszeichen: `#` am Anfang oder nach
# Leerraum jeder Art (Leerzeichen, Tabulator). Ein `#` mitten im Wert bleibt.
_COMMENT = re.compile(r"(?:^|\s)#.*", re.DOTALL)
_EXPORT = re.compile(r"export\s+")


def find_key(
    config: Config,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> str:
    """Liefert den Key aus der ersten Quelle, die einen hat."""
    env = os.environ if env is None else env

    # Anführungszeichen um den ganzen Wert gehören nie zum Key; sie bleiben
    # stehen, wenn die Variable aus einer Datei ohne Shell gesetzt wurde
    # (etwa ein env-file von Docker).
    key = _unquote(env.get(ENV_KEY, "").replace(_BOM, "").strip())
    if key:
        return check_key(key, f"der Umgebungsvariable {ENV_KEY}")

    if cwd is None:
        try:
            cwd = Path.cwd()
        except OSError:
            # Das Arbeitsverzeichnis gibt es nicht mehr (gelöscht, während die
            # Shell darin stand): dann gibt es dort auch keine .env.
            cwd = None
    if cwd is None:
        dotenv = ".env im Arbeitsverzeichnis (das Verzeichnis gibt es nicht mehr)"
    else:
        dotenv = cwd / ".env"
        key = _from_dotenv(dotenv)
        if key:
            return check_key(key, str(dotenv))

    if config.key_command:
        key = _from_command(config.key_command, config.path)
        if key:
            return check_key(key, f"key_command in {config.path}")
        command_state = "hat keinen Key ausgegeben"
    else:
        command_state = "nicht gesetzt"

    raise KeyNotFoundError(
        "Kein API-Key gefunden. Geprüft: "
        f"1. Umgebungsvariable {ENV_KEY}; "
        f"2. {ENV_KEY} in {dotenv}; "
        f"3. key_command in {config.path} ({command_state})."
    )


def check_key(key: str, source: str) -> str:
    """Gibt den Key zurück oder weist ihn zurück, wenn er kein Header-Wert sein kann.

    Zulässig sind nur sichtbare ASCII-Zeichen. Ein Key mit Steuerzeichen,
    Leerraum im Inneren oder Zeichen außerhalb von ASCII (etwa eine Variable
    mit zwei Zeilen) käme nie bei der API an: Die HTTP-Schicht lehnt den Header
    ab und zitiert ihn dabei in ihrer Fehlermeldung, in Byte-Schreibweise, an
    der kein Ersetzen des Keys mehr greift. Deshalb kommt ein solcher Key gar
    nicht erst bis zum Client. Die Meldung nennt die Quelle, nie den Wert.
    """
    if not key or any(not 0x21 <= ord(char) <= 0x7E for char in key):
        raise KeyNotFoundError(
            f"Der API-Key aus {source} ist unbrauchbar: Er enthält Leerraum, "
            "Steuerzeichen oder Zeichen außerhalb von ASCII (etwa einen "
            "Zeilenumbruch im Wert)."
        )
    return key


def _from_dotenv(path: Path) -> str | None:
    try:
        raw = path.read_bytes()
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None
    except OSError as exc:
        # Eine .env, die da ist, aber nicht gelesen werden kann, wird gemeldet
        # statt übergangen: Sonst gewönne still die nächste Quelle.
        raise KeyNotFoundError(f"{path} ist nicht lesbar: {os_reason(exc)}") from None
    return _assignment(_decode(raw))


def _decode(raw: bytes) -> str:
    """Text einer .env oder der Ausgabe von key_command.

    UTF-8; mit dem BOM von UTF-16 davor UTF-16 (so schreibt die Umleitung `>`
    der Windows PowerShell). Das BOM von UTF-8 entfernt _lines. Ungültige
    Bytes werden ersetzt und scheitern dann an check_key, ohne zitiert zu werden.
    """
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


def _from_command(command: str, config_path: Path) -> str | None:
    try:
        argv = shlex.split(command)
    except ValueError:
        # shlex scheitert nur an offenen Anführungszeichen oder einem
        # Rückstrich am Ende. Das Kommando selbst wird nicht zitiert: Es kann
        # Zugangsdaten tragen.
        raise KeyNotFoundError(
            f"key_command in {config_path} lässt sich nicht in Wörter zerlegen: "
            "Ein Anführungszeichen ist nicht geschlossen oder das Kommando "
            "endet mit einem Rückstrich."
        ) from None
    if not argv:
        return None
    try:
        # Ohne Shell: Das Kommando wird in Wörter zerlegt und direkt gestartet.
        # stderr läuft durch, damit eine Rückfrage oder Fehlermeldung des
        # Kommandos sichtbar bleibt; stdout (der Key) wird nie ausgegeben.
        result = subprocess.run(
            argv,
            stdout=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            timeout=KEY_COMMAND_TIMEOUT_S,
            check=False,
        )
    except FileNotFoundError:
        # Das Programm wird nicht beim Namen genannt: Wer statt eines Kommandos
        # versehentlich den Key selbst einträgt, läse ihn sonst in der Meldung.
        raise KeyNotFoundError(
            f"key_command in {config_path}: Das Programm (das erste Wort des "
            "Kommandos) wurde nicht gefunden."
        ) from None
    except subprocess.TimeoutExpired:
        raise KeyNotFoundError(
            f"key_command in {config_path} hat nach {KEY_COMMAND_TIMEOUT_S} s nicht geantwortet"
        ) from None
    except (OSError, ValueError) as exc:
        # ValueError: ein Wort mit Nullbyte. Auch hier nur die Fehlerart.
        reason = os_reason(exc) if isinstance(exc, OSError) else "ungültiges Zeichen im Kommando"
        raise KeyNotFoundError(
            f"key_command in {config_path} lässt sich nicht starten: {reason}"
        ) from None
    if result.returncode != 0:
        raise KeyNotFoundError(
            f"key_command in {config_path} endete mit Exit-Code {result.returncode}"
        )
    return parse_command_output(_decode(result.stdout))


def parse_command_output(output: str) -> str | None:
    """Liest den Key aus der Ausgabe von key_command.

    Zwei Formen: eine Zeile `OPENAI_API_KEY=...` (irgendwo in der Ausgabe) oder
    der nackte Key als einzige nicht leere Zeile.
    """
    key = _assignment(output)
    if key:
        return key
    lines = _lines(output)
    # Der nackte Key ist ein einziges Wort: kein `=`, kein Leerraum irgendeiner Art.
    if len(lines) != 1 or "=" in lines[0] or len(lines[0].split()) != 1:
        return None
    return _unquote(lines[0]) or None


def _lines(text: str) -> list[str]:
    """Nicht leere Zeilen ohne BOM und ohne Leerraum am Rand."""
    lines = (line.strip() for line in text.replace(_BOM, "").splitlines())
    return [line for line in lines if line]


def _assignment(text: str) -> str | None:
    """Wert der letzten Zeile `OPENAI_API_KEY=...` (auch mit `export` davor)."""
    found = None
    for line in _lines(text):
        line = _EXPORT.sub("", line, count=1) if _EXPORT.match(line) else line
        name, sep, value = line.partition("=")
        if sep and name.strip() == ENV_KEY:
            value = value.strip()
            value = _strip_comment(value)
            if value:
                found = value
    return found


def _strip_comment(value: str) -> str:
    """Wert ohne Anführungszeichen und ohne Kommentar dahinter."""
    quote = value[:1]
    if quote in ("'", '"'):
        end = value.find(quote, 1)
        if end != -1:
            rest = value[end + 1:].strip()
            if not rest or rest.startswith("#"):
                return value[1:end].strip()
        return _unquote(value)
    return _COMMENT.sub("", value, count=1).rstrip()


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1].strip()
    return value
