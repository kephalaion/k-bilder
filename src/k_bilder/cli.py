"""Kommandozeile von k-bilder: argparse mit Unterbefehlen."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Sequence

from . import __version__, api, config as config_module
from .errors import KBilderError, one_line, os_reason
from .german_argparse import GermanArgumentParser

EXIT_ERROR = 1
EXIT_INTERRUPTED = 130  # 128 + SIGINT, wie es eine Shell meldet
EXIT_BROKEN_PIPE = 141  # 128 + SIGPIPE


def build_parser() -> argparse.ArgumentParser:
    # GermanArgumentParser gibt alle Texte, die argparse selbst erzeugt, deutsch
    # aus; Unterbefehle erben das, weil add_subparsers dieselbe Klasse nimmt.
    parser = GermanArgumentParser(
        prog="k-bilder",
        description="Bilder über die OpenAI-Bild-API erzeugen und bearbeiten.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"k-bilder {__version__}",
    )
    parser._positionals.title = "Unterbefehle"

    # Optionen, die jeder Unterbefehl mit API-Zugriff kennt.
    common = GermanArgumentParser(add_help=False)
    common.add_argument(
        "--base-url",
        metavar="URL",
        help="Basis-URL der API, etwa ein LiteLLM-Proxy "
        "(Vorrang vor OPENAI_BASE_URL und der Konfiguration)",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="BEFEHL")

    models = subparsers.add_parser(
        "models",
        parents=[common],
        help="Bildmodelle zeigen, die der API-Key sieht",
        description="Zeigt die Bildmodelle, die der API-Key bei der API sieht, "
        "und markiert die Modelle der konfigurierten Stufen.",
    )
    models.add_argument(
        "--all",
        action="store_true",
        help="alle Modelle des Keys zeigen, nicht nur die Bildmodelle",
    )
    models.set_defaults(func=cmd_models)

    return parser


def cmd_models(args: argparse.Namespace) -> int:
    config = config_module.load_config(overrides={"base_url": args.base_url})
    client = api.create_client(config)
    if args.all:
        listed = api.list_models(client)
    else:
        listed = api.list_image_models(client)

    tiers_by_model: dict[str, list[str]] = {}
    for name, tier in config.tiers.items():
        tiers_by_model.setdefault(tier.model, []).append(name)

    for model_id in listed:
        names = tiers_by_model.get(model_id)
        if names:
            _out(f"{model_id}  [Stufe {', '.join(sorted(names))}]")
        else:
            _out(model_id)

    for name, tier in sorted(config.tiers.items()):
        if tier.model not in listed:
            _report(
                f"Warnung: Das Modell '{tier.model}' der Stufe '{name}' "
                "ist nicht in der Liste.",
                prefix="",
            )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Einstiegspunkt. Jeder Fehler endet als eine Zeile auf stderr, ohne Traceback.

    `SystemExit` von argparse (Hilfe, Version, nicht zerlegbarer Aufruf) läuft
    durch; der Exit-Code ist dann 0 bzw. 2.
    """
    _make_streams_tolerant()
    try:
        try:
            return _run(argv)
        finally:
            # Hier schreiben, nicht erst beim Ende des Interpreters: Ist die
            # Pipe hinter stdout schon zu (`k-bilder models | head -1`), käme
            # der Fehler sonst dort, als „Exception ignored“ mit Traceback.
            _flush(sys.stdout)
    except BrokenPipeError:
        _discard_stdout()
        return EXIT_BROKEN_PIPE
    except KeyboardInterrupt:
        _report("abgebrochen")
        return EXIT_INTERRUPTED
    except OSError as exc:  # stdout ließ sich nicht schreiben, etwa Platte voll
        _discard_stdout()
        _report(f"Die Ausgabe ließ sich nicht schreiben: {os_reason(exc)}")
        return EXIT_ERROR


def _run(argv: Sequence[str] | None) -> int:
    try:
        parser = build_parser()
        args = parser.parse_args(argv)
        func = getattr(args, "func", None)
        if func is None:
            parser.print_help()
            return 0
        return func(args)
    except KBilderError as exc:
        _report(str(exc))
        return EXIT_ERROR
    except BrokenPipeError:
        raise
    except Exception as exc:
        # Nur die Fehlerart, nicht der Text: Ein unerwarteter Fehler könnte
        # den Key zitieren, und sein Text wäre nicht deutsch.
        _report(
            f"Unerwarteter Fehler ({type(exc).__name__}); "
            "das ist ein Fehler in k-bilder, nicht in der Eingabe."
        )
        return EXIT_ERROR


def _out(line: str) -> None:
    print(one_line(line))


def _report(message: str, prefix: str = "k-bilder: ") -> None:
    """Schreibt eine Zeile auf stderr; ein nicht beschreibbares stderr ist kein Fehler."""
    try:
        print(one_line(prefix + message), file=sys.stderr)
        sys.stderr.flush()
    except (OSError, ValueError, AttributeError):
        pass


def _make_streams_tolerant() -> None:
    # Die Texte sind deutsch. Kann die Kodierung von stdout ein Zeichen nicht
    # darstellen (etwa ASCII über PYTHONIOENCODING), soll die Ausgabe es
    # umschreiben statt mit UnicodeEncodeError zu enden. stderr tut das schon.
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(errors="backslashreplace")
        except (OSError, ValueError, LookupError):
            pass


def _flush(stream) -> None:
    try:
        stream.flush()
    except BrokenPipeError:
        raise
    except (ValueError, AttributeError):  # geschlossen oder gar nicht vorhanden
        pass


def _discard_stdout() -> None:
    """Lenkt stdout nach /dev/null, damit das Ende des Interpreters nicht erneut scheitert."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except (OSError, ValueError, AttributeError):
        pass


if __name__ == "__main__":
    sys.exit(main())
