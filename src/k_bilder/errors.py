"""Fehler, die die CLI als einzeilige Meldung auf stderr ausgibt."""

from __future__ import annotations

import errno


class KBilderError(Exception):
    """Basis aller erwarteten Fehler; der Text ist die Meldung für den Nutzer."""

    exit_code = 1


class ConfigError(KBilderError):
    """Die Konfiguration ist nicht lesbar oder enthält einen falschen Wert."""


class KeyNotFoundError(KBilderError):
    """Keine Quelle der Key-Kette hat einen Key geliefert, oder eine ist kaputt."""


class ApiError(KBilderError):
    """Die API hat den Aufruf abgelehnt oder war nicht erreichbar."""


class InputError(KBilderError):
    """Eine Eingabe taugt nicht: Größe, Ausgabepfad, Prompt, Referenzbild, Maske."""


class ImageError(KBilderError):
    """Ein Bild der Antwort taugt nicht oder ließ sich nicht schreiben."""


class CostLogError(KBilderError):
    """Das Kostenlog ist nicht lesbar oder nicht beschreibbar."""


class LimitReachedError(KBilderError):
    """Das Kostenlimit des Monats ist erreicht; es wird kein Bild erzeugt."""

    exit_code = 3


def one_line(text: str) -> str:
    """Macht aus einem Text eine Zeile aus druckbaren Zeichen.

    Zeilenumbrüche, Steuerzeichen und alles andere nicht Druckbare (auch
    Ersatzzeichen aus Pfaden mit ungültigen Bytes) werden zu Leerraum, Folgen
    von Leerraum zu einem Leerzeichen. Meldungen zitieren Pfade, Schlüsselnamen
    und Werte aus Konfiguration und API; so bleibt jede Meldung eine Zeile.
    """
    return " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())


_OS_REASONS = {
    errno.ENOENT: "nicht vorhanden",
    errno.EACCES: "keine Berechtigung",
    errno.EPERM: "nicht erlaubt",
    errno.EISDIR: "ist ein Verzeichnis",
    errno.ENOTDIR: "ein Teil des Pfads ist kein Verzeichnis",
    errno.ENOEXEC: "keine ausführbare Datei",
    errno.ELOOP: "zu viele symbolische Links",
    errno.ENAMETOOLONG: "Name zu lang",
    errno.EIO: "Ein-/Ausgabefehler",
    errno.ENOSPC: "kein Platz mehr auf dem Datenträger",
    errno.EMFILE: "zu viele offene Dateien",
    errno.EEXIST: "ist schon vorhanden",
    errno.EROFS: "das Dateisystem ist nur lesbar",
    errno.EFBIG: "die Datei wird zu groß",
}


def os_reason(exc: OSError) -> str:
    """Deutscher Grund eines Betriebssystemfehlers; unbekannte als Fehlernummer."""
    reason = _OS_REASONS.get(exc.errno) if exc.errno is not None else None
    if reason:
        return reason
    if exc.errno is not None:
        return f"Betriebssystemfehler {exc.errno}"
    return type(exc).__name__
