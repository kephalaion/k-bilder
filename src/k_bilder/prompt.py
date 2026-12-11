"""Der Prompt: aus `--prompt`, aus einer Datei oder von stdin."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import BinaryIO

from .errors import InputError, os_reason

STDIN = "-"


def read_prompt(text: str | None, file: str | None, stdin: BinaryIO | None = None) -> str:
    """Liefert den Prompt ohne Leerraum am Rand; ein leerer ist ein Fehler."""
    if text is not None:
        source = "--prompt"
        prompt = text
    elif file == STDIN:
        source = "stdin"
        prompt = _decode(_read_stdin(stdin), source)
    elif file is not None:
        source = f"der Prompt-Datei {file}"
        prompt = _decode(_read_file(Path(file)), source)
    else:  # argparse verlangt eine der beiden Optionen
        raise InputError("Es fehlt der Prompt: --prompt oder --prompt-file.")
    prompt = prompt.strip()
    if not prompt:
        raise InputError(f"Der Prompt aus {source} ist leer.")
    try:
        prompt.encode("utf-8")
    except UnicodeEncodeError:
        # Ein Argument mit Bytes, die kein UTF-8 sind, kommt als Ersatzzeichen
        # an; als JSON ließe es sich nicht senden.
        raise InputError(
            f"Der Prompt aus {source} enthält Bytes, die kein gültiges UTF-8 sind."
        ) from None
    return prompt


def _read_stdin(stdin: BinaryIO | None) -> bytes:
    stream = stdin if stdin is not None else getattr(sys.stdin, "buffer", None)
    if stream is None:
        raise InputError("Der Prompt soll von stdin kommen, aber es gibt kein stdin.")
    try:
        return stream.read()
    except OSError as exc:
        raise InputError(f"Der Prompt ließ sich nicht von stdin lesen: {os_reason(exc)}") from None


def _read_file(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise InputError(f"Die Prompt-Datei {path} ist nicht lesbar: {os_reason(exc)}") from None


def _decode(raw: bytes, source: str) -> str:
    """UTF-8, mit oder ohne BOM; mit dem BOM von UTF-16 davor UTF-16."""
    try:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            return raw.decode("utf-16")
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InputError(f"Der Prompt aus {source} ist nicht in UTF-8 kodiert.") from None
