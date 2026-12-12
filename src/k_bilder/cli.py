"""Kommandozeile von k-bilder: argparse mit Unterbefehlen."""

from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from . import __version__, api, config as config_module, costs, images, jobs
from . import prompt as prompt_module
from . import skill as skill_module
from . import upgrade as upgrade_module
from .errors import InputError, KBilderError, one_line, os_reason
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

    gen = subparsers.add_parser(
        "gen",
        parents=[common],
        help="Bild aus einem Prompt erzeugen",
        description="Erzeugt ein oder mehrere Bilder aus einem Prompt und schreibt sie "
        "an den Ausgabepfad.",
    )
    _add_job_options(gen)
    _add_picture_options(gen, size_default="auto")
    gen.set_defaults(func=cmd_gen)

    edit = subparsers.add_parser(
        "edit",
        parents=[common],
        help="Bild aus Referenzbildern bearbeiten",
        description="Bearbeitet ein oder mehrere Referenzbilder nach einem Prompt, "
        "auf Wunsch mit einer Maske, und schreibt das Ergebnis an den Ausgabepfad.",
    )
    edit.add_argument(
        "--image",
        dest="images",
        action="append",
        required=True,
        metavar="REF",
        help=f"Referenzbild (PNG, JPEG oder WebP); mehrfach, höchstens "
        f"{images.MAX_REFERENCES}; das erste ist das Bild, das bearbeitet wird",
    )
    edit.add_argument(
        "--mask",
        metavar="MASKE",
        help="Maske: so groß wie das erste Bild, mit Alpha-Kanal; bearbeitet "
        "werden die durchsichtigen Stellen",
    )
    _add_job_options(edit)
    _add_picture_options(
        edit,
        size_default="die Größe des ersten Bilds, wenn die API sie annimmt, sonst auto",
    )
    edit.set_defaults(func=cmd_edit)

    sticker = subparsers.add_parser(
        "sticker",
        parents=[common],
        help="Sticker erzeugen (512x512 WebP, durchsichtig)",
        description="Erzeugt ein quadratisches Bild mit durchsichtigem Hintergrund, "
        "verkleinert es auf 512x512 px und speichert es als WebP mit Alpha-Kanal, "
        "wie Telegram es für statische Sticker verlangt.",
    )
    _add_job_options(sticker)
    sticker.set_defaults(func=cmd_sticker)

    costs_parser = subparsers.add_parser(
        "costs",
        help="Kosten aus dem Kostenlog zeigen",
        description="Zeigt die Summe des laufenden Monats gegen das Limit und darunter "
        "die Summen je Monat und je Modell; mit --monat die Aufrufe eines Monats.",
    )
    costs_parser.add_argument(
        "--monat",
        type=_month,
        metavar="JJJJ-MM",
        help="die einzelnen Aufrufe dieses Monats zeigen",
    )
    costs_parser.add_argument(
        "--json",
        action="store_true",
        help="Ergebnis als ein JSON-Objekt ausgeben",
    )
    costs_parser.set_defaults(func=cmd_costs)

    skill_parser = subparsers.add_parser(
        "skill",
        help="den mitgelieferten Skill für Claude Code installieren",
        description="Verwaltet den Skill, der Assistenten Aufruf und Prompt-Regeln von "
        "k-bilder erklärt.",
    )
    skill_parser._positionals.title = "Aktionen"
    skill_actions = skill_parser.add_subparsers(dest="skill_action", metavar="AKTION")
    skill_actions.required = True
    skill_install = skill_actions.add_parser(
        "install",
        help="Skill nach ~/.claude/skills/k-bilder/ schreiben",
        description="Schreibt den Skill in der Version dieses Pakets nach "
        "~/.claude/skills/k-bilder/SKILL.md und ersetzt eine vorhandene Fassung.",
    )
    skill_install.set_defaults(func=cmd_skill_install)

    upgrade_parser = subparsers.add_parser(
        "upgrade",
        help="auf das neueste Release aktualisieren oder danach sehen",
        description="Installiert das neueste Release von k-bilder mit uv und schreibt "
        "danach den Skill neu. Mit --check nur nachsehen: Exit-Code 0 heißt aktuell, "
        "10 Upgrade verfügbar, 1 Prüfung gescheitert.",
    )
    upgrade_parser.add_argument(
        "--check",
        action="store_true",
        help="nur prüfen, ob ein neueres Release da ist; nichts installieren",
    )
    upgrade_parser.add_argument(
        "--json",
        action="store_true",
        help="mit --check: Ergebnis als ein JSON-Objekt ausgeben",
    )
    upgrade_parser.set_defaults(func=cmd_upgrade)

    return parser


EXIT_UPGRADE_AVAILABLE = 10


def cmd_upgrade(args: argparse.Namespace) -> int:
    if args.check:
        return _upgrade_check(args.json)
    if args.json:
        raise InputError("--json gilt nur zusammen mit --check.")
    return _upgrade_install()


def _upgrade_check(as_json: bool) -> int:
    installed = upgrade_module.installed_version()
    try:
        result = upgrade_module.check()
    except upgrade_module.UpgradeError as exc:
        if as_json:
            print(
                json.dumps(
                    {
                        "installiert": installed,
                        "neueste": None,
                        "upgrade_verfuegbar": None,
                        "fehler": str(exc),
                    },
                    ensure_ascii=False,
                )
            )
        _report(f"Die Prüfung auf ein neueres Release ist gescheitert: {exc}")
        return EXIT_ERROR
    if result.installed_unreadable:
        _report(
            f"Hinweis: Die installierte Version ist nicht lesbar ({result.installed}); "
            "das Upgrade gilt deshalb als verfügbar."
        )
    if as_json:
        print(
            json.dumps(
                {
                    "installiert": result.installed,
                    "neueste": result.latest,
                    "upgrade_verfuegbar": result.upgrade_available,
                },
                ensure_ascii=False,
            )
        )
    elif result.upgrade_available:
        print(
            one_line(
                f"Upgrade verfügbar: k-bilder {result.installed} ist installiert, "
                f"{result.latest} ist das neueste Release; installieren mit k-bilder upgrade."
            )
        )
    else:
        print(
            one_line(
                f"k-bilder {result.installed} ist aktuell (neuestes Release {result.latest})."
            )
        )
    return EXIT_UPGRADE_AVAILABLE if result.upgrade_available else 0


def _upgrade_install() -> int:
    # Erst prüfen, ob dieses k-bilder eine uv-Tool-Installation ist; sonst
    # entstünde eine zweite Installation neben der laufenden.
    uv = upgrade_module.find_uv()
    upgrade_module.ensure_uv_tool_install(uv)
    result = upgrade_module.check()
    if not result.upgrade_available:
        print(
            one_line(
                f"k-bilder {result.installed} ist aktuell (neuestes Release {result.latest}); "
                "nichts zu tun."
            )
        )
        return 0
    print(one_line(f"Installiere k-bilder {result.latest} (bisher {result.installed}) …"))
    _flush(sys.stdout)
    skill_message = upgrade_module.install(result.latest, uv)
    print(one_line(f"k-bilder {result.latest} ist installiert. {skill_message}"))
    return 0


def cmd_skill_install(args: argparse.Namespace) -> int:
    target = skill_module.install()
    print(one_line(f"Skill installiert: {target} (k-bilder {__version__})"))
    return 0


def _month(text: str) -> str:
    try:
        return costs.check_month(text.strip())
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"erwartet einen Monat als JJJJ-MM, etwa 2026-12, nicht {text!r}"
        ) from None


def _add_job_options(parser: argparse.ArgumentParser) -> None:
    """Optionen, die jeder Bildbefehl kennt."""
    parser.add_argument(
        "-o",
        "--output",
        required=True,
        metavar="PFAD",
        help="Ausgabedatei; fehlende Verzeichnisse werden angelegt",
    )
    prompt = parser.add_mutually_exclusive_group(required=True)
    prompt.add_argument("--prompt", metavar="TEXT", help="der Prompt")
    prompt.add_argument(
        "--prompt-file",
        metavar="DATEI",
        help="Datei mit dem Prompt (UTF-8); - liest von stdin",
    )
    parser.add_argument(
        "--stufe",
        dest="tier",
        metavar="STUFE",
        help="Stufe aus der Konfiguration, wählt Modell und Qualität "
        "(eingebaut: hoch, guenstig; Standard: default_tier)",
    )
    parser.add_argument("--model", metavar="M", help="Modell; überschreibt das der Stufe")
    parser.add_argument(
        "--quality",
        choices=jobs.QUALITIES,
        metavar="Q",
        help=f"Qualität ({', '.join(jobs.QUALITIES)}); überschreibt die der Stufe",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="vorhandene Ausgabedateien überschreiben",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Ergebnis als ein JSON-Objekt ausgeben",
    )


def _add_picture_options(parser: argparse.ArgumentParser, size_default: str) -> None:
    """Optionen für Größe, Format und Anzahl (gen und edit)."""
    parser.add_argument(
        "--size",
        metavar="GRÖSSE",
        help="auto, BREITExHÖHE (Kanten Vielfache von 16) oder die Kürzel "
        f"2K (2048x2048) und 4K (3840x2160); Standard: {size_default}",
    )
    parser.add_argument(
        "--format",
        dest="file_format",
        choices=images.FORMATS,
        help="Bildformat; Standard: aus der Endung von -o, sonst webp",
    )
    parser.add_argument(
        "--compression",
        type=_int_range(0, 100),
        metavar="0-100",
        help=f"Kompression für webp und jpeg; Standard: {images.DEFAULT_COMPRESSION}",
    )
    parser.add_argument(
        "-n",
        dest="count",
        type=_int_range(1, jobs.MAX_VARIANTS),
        default=1,
        metavar="ANZAHL",
        help=f"Anzahl der Varianten (1 bis {jobs.MAX_VARIANTS}); "
        "ab 2 bekommt jede Datei einen Zähler vor der Endung",
    )
    parser.add_argument(
        "--transparent",
        action="store_true",
        help="durchsichtiger Hintergrund (nur webp und png); ein Bild ohne "
        "durchsichtige Pixel gilt als Fehler",
    )


def _int_range(low: int, high: int):
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"keine ganze Zahl: {text!r}") from None
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(
                f"muss zwischen {low} und {high} liegen, ist aber {value}"
            )
        return value

    return parse


def cmd_gen(args: argparse.Namespace) -> int:
    config = config_module.load_config(overrides={"base_url": args.base_url})
    common = _job_inputs(args, config)
    job = jobs.Job(command="gen", **common, **_picture_inputs(args, common["output"]))
    return _finish(jobs.run(job, config, warn=_warn), args.json)


def cmd_edit(args: argparse.Namespace) -> int:
    config = config_module.load_config(overrides={"base_url": args.base_url})
    common = _job_inputs(args, config)
    picture = _picture_inputs(args, common["output"])
    if len(args.images) > images.MAX_REFERENCES:
        raise InputError(
            f"Zu viele Referenzbilder: {len(args.images)}, erlaubt sind höchstens "
            f"{images.MAX_REFERENCES}."
        )
    references = tuple(images.read_reference(path, "Das Referenzbild") for path in args.images)
    mask = None
    if args.mask is not None:
        mask = images.read_reference(args.mask, "Die Maske")
        images.check_mask(mask, references[0])
    if args.size is None:
        picture["size"] = _size_of_first(references[0])
    job = jobs.Job(command="edit", **common, **picture, references=references, mask=mask)
    return _finish(jobs.run(job, config, warn=_warn), args.json)


def _size_of_first(first: images.Reference) -> str:
    """Ohne --size bekommt edit die Größe des ersten Bilds.

    Mit `auto` wählt die API selbst und weicht dabei vom Eingabebild ab
    (geprüft am 2026-12-12: aus 1536x768 wurde 1774x887). Nimmt die API die
    Größe des Bilds nicht an, bleibt es bei `auto`, mit einer Warnung.
    """
    size = images.fitting_size(first.size)
    if size is not None:
        return size
    width, height = first.size
    _warn(
        f"Das erste Bild {first.path} ist {width}x{height} px groß; diese Größe nimmt "
        "die API nicht an, sie wählt die Größe des Ergebnisses selbst (auto). Eine "
        "feste Größe gibt --size vor."
    )
    return "auto"


def cmd_sticker(args: argparse.Namespace) -> int:
    config = config_module.load_config(overrides={"base_url": args.base_url})
    common = _job_inputs(args, config)
    if common["output"].suffix.lower() != ".webp":
        raise InputError(
            f"Ein Sticker wird als WebP gespeichert; der Ausgabepfad {common['output']} "
            "muss auf .webp enden."
        )
    job = jobs.Job(
        command="sticker",
        **common,
        size=jobs.STICKER_REQUEST_SIZE,
        file_format="webp",
        # Die API liefert verlustfrei; verkleinert und als WebP gespeichert wird lokal.
        api_format="png",
        transparent=True,
        sticker=True,
    )
    return _finish(jobs.run(job, config, warn=_warn), args.json)


def _finish(result: jobs.Result, as_json: bool) -> int:
    _print_result(result, as_json)
    # Die Bilder sind geschrieben, aber ihre Kosten fehlen im Log; die Warnung
    # dazu steht schon auf stderr.
    return EXIT_ERROR if result.log_failed else 0


def _job_inputs(args: argparse.Namespace, config) -> dict:
    """Die Eingaben jedes Bildbefehls, geprüft, ohne die API zu fragen."""
    model, quality = jobs.resolve_model(config, args.tier, args.model, args.quality)
    return {
        "output": _output_path(args.output),
        "prompt": prompt_module.read_prompt(args.prompt, args.prompt_file),
        "model": model,
        "quality": quality,
        "force": args.force,
    }


def _picture_inputs(args: argparse.Namespace, output: Path) -> dict:
    """Größe, Format, Kompression, Anzahl und Transparenz von gen und edit, geprüft."""
    file_format = images.resolve_format(output, args.file_format)
    if args.compression is not None and file_format not in images.COMPRESSIBLE:
        raise InputError(
            f"--compression gilt nur für webp und jpeg, nicht für {file_format}."
        )
    if args.transparent and file_format not in images.TRANSPARENT_FORMATS:
        raise InputError(
            f"--transparent geht nur mit webp oder png, nicht mit {file_format}."
        )
    compression = None
    if file_format in images.COMPRESSIBLE:
        compression = (
            images.DEFAULT_COMPRESSION if args.compression is None else args.compression
        )
    return {
        "size": images.parse_size(args.size) if args.size is not None else "auto",
        "file_format": file_format,
        "compression": compression,
        "count": args.count,
        "transparent": args.transparent,
    }


def _output_path(text: str) -> Path:
    """Der Ausgabepfad, absolut, soweit das Arbeitsverzeichnis bestimmbar ist."""
    if not text.strip():
        raise InputError("Der Ausgabepfad (-o) ist leer.")
    if text.endswith(("/", os.sep)):
        raise InputError(f"Der Ausgabepfad {text} nennt ein Verzeichnis, keine Datei.")
    path = Path(text)
    try:
        return path.absolute()
    except OSError:  # Das Arbeitsverzeichnis gibt es nicht mehr.
        return path


def _print_result(result: jobs.Result, as_json: bool) -> None:
    if as_json:
        print(json.dumps(_result_dict(result), ensure_ascii=False))
        return
    for path in result.files:
        print(one_line(str(path)))
    if result.note == costs.NOTE_UNKNOWN:
        cost_text = "Kosten unbekannt (mit 0 USD geloggt)"
    else:
        cost_text = f"Kosten {result.usd:.4f} USD"
        if result.note:
            cost_text += f" ({result.note})"
    print(
        one_line(
            f"Modell {result.model}, Größe {result.size}, Qualität {result.quality}, "
            f"Tokens {_tokens_text(result.tokens)}, {cost_text}, "
            f"Monat {result.month}: {result.month_total:.4f} von {result.limit:.2f} USD"
        )
    )


def _tokens_text(tokens: costs.Tokens | None) -> str:
    if tokens is None:
        return "unbekannt"
    if tokens.text_input is None:
        return f"Input {tokens.image_input} (ohne Aufteilung), Output {tokens.output}"
    return (
        f"Text-Input {tokens.text_input}, Bild-Input {tokens.image_input}, "
        f"Output {tokens.output}"
    )


def _tokens_dict(tokens: costs.Tokens | None) -> dict | None:
    if tokens is None:
        return None
    return {
        "text_input": tokens.text_input,
        "bild_input": tokens.image_input,
        "output": tokens.output,
    }


def _result_dict(result: jobs.Result) -> dict:
    return {
        "dateien": [str(path) for path in result.files],
        "modell": result.model,
        "groesse": result.size,
        "qualitaet": result.quality,
        "format": result.file_format,
        "tokens": _tokens_dict(result.tokens),
        "kosten_usd": float(result.usd),
        "kostenvermerk": result.note,
        "monat": result.month,
        "monatssumme_usd": float(result.month_total),
        "limit_usd": float(result.limit),
        "kostenlog_geschrieben": not result.log_failed,
    }


def _warn(message: str) -> None:
    _report(f"Warnung: {message}")


def cmd_costs(args: argparse.Namespace) -> int:
    config = config_module.load_config()
    log = costs.CostLog(costs.log_path())
    entries = log.entries()
    month = costs.month_of(costs.now())
    limit = Decimal(str(config.limit_usd))
    current = costs.month_summary(entries, month)
    shown = [e for e in entries if e.month == args.monat] if args.monat else None

    if args.json:
        report = {
            "kostenlog": str(log.path),
            "monat": month,
            "monatssumme_usd": float(current.usd),
            "limit_usd": float(limit),
            "limit_erreicht": current.usd >= limit,
            "aufrufe_unbekannt": current.unknown,
            "aufrufe_geschaetzt": current.estimated,
            "je_monat": [_summary_dict(s, "monat") for s in costs.summarize(entries, _by_month)],
            "je_modell": [_summary_dict(s, "modell") for s in costs.summarize(entries, _by_model)],
        }
        if shown is not None:
            report["aufrufe"] = {"monat": args.monat, "liste": [_entry_dict(e) for e in shown]}
        print(json.dumps(report, ensure_ascii=False))
        return 0

    line = f"Monat {month}: {current.usd:.4f} von {limit:.2f} USD"
    if current.usd >= limit:
        line += " (Limit erreicht, es werden keine Bilder erzeugt)"
    else:
        line += f" (noch frei: {limit - current.usd:.4f} USD)"
    print(line)
    if current.unknown or current.estimated:
        print(f"  {_uncertain_text(current)}")
    print(one_line(f"Kostenlog: {log.path}"))
    if not entries:
        print("Noch keine Aufrufe im Kostenlog.")
        return 0
    if shown is not None:
        _print_calls(args.monat, shown)
        return 0
    print()
    print("Je Monat:")
    for summary in costs.summarize(entries, _by_month):
        _print_summary(summary)
    print()
    print("Je Modell:")
    for summary in costs.summarize(entries, _by_model):
        _print_summary(summary)
    return 0


def _by_month(entry: costs.Entry) -> str:
    return entry.month


def _by_model(entry: costs.Entry) -> str:
    return entry.model


def _calls(count: int) -> str:
    return f"{count} Aufruf" if count == 1 else f"{count} Aufrufe"


def _uncertain_text(summary: costs.Summary) -> str:
    """Hinweis, dass die Summe Aufrufe ohne sichere Kosten enthält."""
    parts = []
    if summary.unknown:
        parts.append(
            f"{_calls(summary.unknown)} mit unbekannten Kosten (ohne usage, mit 0 USD gezählt)"
        )
    if summary.estimated:
        parts.append(f"{_calls(summary.estimated)} mit geschätzten Kosten")
    text = "Darin " + " und ".join(parts) + "."
    if summary.unknown:
        text += " Die Summe kann zu niedrig sein."
    return text


def _print_columns(*fields: object) -> None:
    """Eine eingerückte Zeile; jedes Feld bleibt einzeilig, die Abstände bleiben."""
    print("  " + "  ".join(one_line(str(field)) for field in fields))


def _print_summary(summary: costs.Summary) -> None:
    fields = [summary.key, f"{summary.usd:.4f} USD", _calls(summary.calls)]
    extra = []
    if summary.unknown:
        extra.append(f"{summary.unknown} unbekannt")
    if summary.estimated:
        extra.append(f"{summary.estimated} geschätzt")
    if extra:
        fields.append(f"(davon {', '.join(extra)})")
    _print_columns(*fields)


def _print_calls(month: str, entries: list[costs.Entry]) -> None:
    print()
    if not entries:
        print(f"Keine Aufrufe im Monat {month}.")
        return
    summary = costs.month_summary(entries, month)
    print(f"Aufrufe im Monat {month}: {_calls(summary.calls)}, {summary.usd:.4f} USD")
    if summary.unknown or summary.estimated:
        print(f"  {_uncertain_text(summary)}")
    for entry in entries:
        if entry.note == costs.NOTE_UNKNOWN:
            cost_text = "Kosten unbekannt"
        else:
            cost_text = f"{entry.usd:.4f} USD" + (f" ({entry.note})" if entry.note else "")
        _print_columns(
            entry.timestamp,
            entry.command,
            entry.model,
            entry.size,
            entry.quality,
            f"{entry.count} Bild" if entry.count == 1 else f"{entry.count} Bilder",
            cost_text,
            entry.output,
        )


def _summary_dict(summary: costs.Summary, key: str) -> dict:
    return {
        key: summary.key,
        "usd": float(summary.usd),
        "aufrufe": summary.calls,
        "unbekannt": summary.unknown,
        "geschaetzt": summary.estimated,
    }


def _entry_dict(entry: costs.Entry) -> dict:
    return {
        "zeitstempel": entry.timestamp,
        "befehl": entry.command,
        "modell": entry.model,
        "groesse": entry.size,
        "qualitaet": entry.quality,
        "anzahl": entry.count,
        "tokens": _tokens_dict(entry.tokens),
        "usd": float(entry.usd),
        "kostenvermerk": entry.note,
        "ausgabepfad": entry.output,
        "arbeitsverzeichnis": entry.workdir,
    }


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
        # Die ids hat api.list_models geprüft (druckbar, ohne Leerraum); die
        # Namen der Stufen stammen aus der Konfiguration und bleiben eine Zeile.
        names = tiers_by_model.get(model_id)
        if names:
            print(f"{model_id}  [Stufe {one_line(', '.join(sorted(names)))}]")
        else:
            print(model_id)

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
        return exc.exit_code
    except BrokenPipeError:
        raise
    except Exception as exc:
        # Nur die Fehlerart, nicht der Text: Ein unerwarteter Fehler könnte
        # den Key zitieren, und sein Text wäre nicht deutsch.
        _report(
            f"Unerwarteter Fehler ({type(exc).__name__}); "
            "vermutlich ein Fehler in k-bilder selbst."
        )
        return EXIT_ERROR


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
