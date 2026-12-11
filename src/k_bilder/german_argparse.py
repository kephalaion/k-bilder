"""argparse mit deutschen Texten.

argparse erzeugt einen Teil seiner Texte selbst: Fehlermeldungen von
`parse_args`, die Kopfzeile „usage:“, die Überschriften der Hilfe und den Text
von `-h/--help`. Es holt sie über die Modulvariablen `argparse._` und
`argparse.ngettext`. `GermanArgumentParser` tauscht beide für die Dauer seiner
eigenen Aufrufe gegen die Tabelle unten und stellt sie danach wieder her; andere
Nutzer von argparse im selben Prozess sehen davon nichts.

Unterbefehle erben das Verhalten: `add_subparsers` erzeugt Unterparser mit der
Klasse des Parsers, an dem es aufgerufen wird.

Ein Text, den die Tabelle nicht kennt (etwa aus einer neueren Python-Version),
bleibt englisch. `tests/test_cli.py` prüft deshalb, dass die Tabelle alle Texte
des laufenden Python kennt.
"""

from __future__ import annotations

import argparse
import sys
from contextlib import contextmanager
from typing import Iterator

from .errors import one_line

# Texte, die ein Nutzer der Kommandozeile sehen kann. Die Schlüssel sind die
# englischen Vorlagen aus argparse (Python 3.9 bis 3.14), Platzhalter bleiben.
TRANSLATIONS: dict[str, str] = {
    "usage: ": "Aufruf: ",
    "positional arguments": "Argumente",
    "optional arguments": "Optionen",
    "options": "Optionen",
    "subcommands": "Unterbefehle",
    "%(heading)s:": "%(heading)s:",
    " (default: %(default)s)": " (Standard: %(default)s)",
    "show this help message and exit": "diese Hilfe zeigen und beenden",
    "show program's version number and exit": "Version ausgeben und beenden",
    "%(prog)s: error: %(message)s\n": "%(prog)s: %(message)s\n",
    "%(prog)s: warning: %(message)s\n": "%(prog)s: Warnung: %(message)s\n",
    "argument %(argument_name)s: %(message)s": "Argument %(argument_name)s: %(message)s",
    "the following arguments are required: %s": "diese Argumente fehlen: %s",
    "unrecognized arguments: %s": "unbekannte Argumente: %s",
    "expected one argument": "erwartet genau einen Wert",
    "expected at most one argument": "erwartet höchstens einen Wert",
    "expected at least one argument": "erwartet mindestens einen Wert",
    "ignored explicit argument %r": "nimmt keinen Wert, bekam aber %r",
    "invalid choice: %(value)r (choose from %(choices)s)": (
        "ungültige Auswahl %(value)r (möglich: %(choices)s)"
    ),
    "invalid choice: %(value)r, maybe you meant %(closest)r? (choose from %(choices)s)": (
        "ungültige Auswahl %(value)r, vielleicht ist %(closest)r gemeint? "
        "(möglich: %(choices)s)"
    ),
    "unknown parser %(parser_name)r (choices: %(choices)s)": (
        "unbekannter Unterbefehl %(parser_name)r (möglich: %(choices)s)"
    ),
    "invalid %(type)s value: %(value)r": "ungültiger Wert %(value)r (erwartet: %(type)s)",
    "ambiguous option: %(option)s could match %(matches)s": (
        "mehrdeutige Option %(option)s, passt auf %(matches)s"
    ),
    "not allowed with argument %s": "nicht zusammen mit dem Argument %s erlaubt",
    "one of the arguments %s is required": "eines der Argumente %s ist nötig",
    "can't open '%(filename)s': %(error)s": (
        "'%(filename)s' lässt sich nicht öffnen: %(error)s"
    ),
    'argument "-" with mode %r': 'Argument "-" mit dem Modus %r',
    "option '%(option)s' is deprecated": "die Option '%(option)s' ist veraltet",
    "argument '%(argument_name)s' is deprecated": (
        "das Argument '%(argument_name)s' ist veraltet"
    ),
    "command '%(parser_name)s' is deprecated": (
        "der Unterbefehl '%(parser_name)s' ist veraltet"
    ),
}

# Vorlagen mit Einzahl und Mehrzahl: Einzahl-Vorlage -> (Einzahl, Mehrzahl).
PLURAL_TRANSLATIONS: dict[str, tuple[str, str]] = {
    "expected %s argument": ("erwartet %s Wert", "erwartet %s Werte"),
}

_VERSION_HELP = TRANSLATIONS["show program's version number and exit"]
# Bis Python 3.10 setzt argparse „argument NAME: “ ohne Übersetzung vor die Meldung.
_ARGUMENT_PREFIX = "argument "


def _translate(message: str) -> str:
    return TRANSLATIONS.get(message, message)


def _translate_plural(singular: str, plural: str, count: int) -> str:
    forms = PLURAL_TRANSLATIONS.get(singular, (singular, plural))
    return forms[0] if count == 1 else forms[1]


@contextmanager
def german_texts() -> Iterator[None]:
    """Lässt argparse innerhalb des Blocks die deutschen Texte verwenden."""
    missing = object()
    saved = (getattr(argparse, "_", missing), getattr(argparse, "ngettext", missing))
    if missing in saved:  # argparse holt seine Texte anders als erwartet
        yield
        return
    argparse._ = _translate  # type: ignore[attr-defined]
    argparse.ngettext = _translate_plural  # type: ignore[attr-defined]
    try:
        yield
    finally:
        argparse._, argparse.ngettext = saved  # type: ignore[attr-defined]


class GermanArgumentParser(argparse.ArgumentParser):
    """ArgumentParser, dessen eigene Texte deutsch sind."""

    def __init__(self, *args, **kwargs):
        # Der Konstruktor legt die Überschriften der Hilfe und -h/--help an.
        with german_texts():
            super().__init__(*args, **kwargs)

    def add_argument(self, *args, **kwargs):
        # Bis Python 3.10 ist der Hilfetext von action="version" nicht übersetzbar.
        if kwargs.get("action") == "version":
            kwargs.setdefault("help", _VERSION_HELP)
        with german_texts():
            return super().add_argument(*args, **kwargs)

    def add_subparsers(self, **kwargs):
        with german_texts():
            return super().add_subparsers(**kwargs)

    def parse_args(self, args=None, namespace=None):
        # Eigens umhüllt: Die Meldung zu unbekannten Argumenten entsteht hier,
        # nicht in parse_known_args.
        with german_texts():
            return super().parse_args(args, namespace)

    def parse_intermixed_args(self, args=None, namespace=None):
        with german_texts():
            return super().parse_intermixed_args(args, namespace)

    def parse_known_args(self, args=None, namespace=None):
        with german_texts():
            return super().parse_known_args(args, namespace)

    def parse_known_intermixed_args(self, args=None, namespace=None):
        with german_texts():
            return super().parse_known_intermixed_args(args, namespace)

    def format_usage(self):
        with german_texts():
            return super().format_usage()

    def format_help(self):
        with german_texts():
            return super().format_help()

    def error(self, message):
        """Gibt den Aufruf und eine deutsche Meldung aus und endet mit Exit-Code 2."""
        if message.startswith(_ARGUMENT_PREFIX):
            message = "Argument " + message[len(_ARGUMENT_PREFIX):]
        self.print_usage(sys.stderr)
        # Die Meldung kann Wörter der Kommandozeile zitieren, also auch
        # Steuerzeichen; sie bleibt eine Zeile.
        self.exit(2, one_line(f"{self.prog}: {message}") + "\n")
