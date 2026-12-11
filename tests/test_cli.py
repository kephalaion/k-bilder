"""Die Kommandozeile als Ganzes: deutsche Texte von argparse, kein Traceback."""

import argparse
import ast
import errno
import inspect
import os
import subprocess
import sys

import pytest

from k_bilder import cli
from k_bilder.errors import one_line
from k_bilder.german_argparse import (
    PLURAL_TRANSLATIONS,
    TRANSLATIONS,
    GermanArgumentParser,
)

# Englische Wörter, die argparse in seine eigenen Texte schreibt.
ENGLISH = (
    "usage",
    "error",
    "argument ",
    "arguments",
    "invalid",
    "choose",
    "expected",
    "required",
    "unrecognized",
    "options:",
    "positional",
    "show this",
    "show program",
)

# Texte von argparse, die nur ein Programmierfehler beim Aufbau des Parsers
# auslöst; ein Nutzer der Kommandozeile sieht sie nie.
DEVELOPER_ONLY = {
    "%r is not callable",
    "'required' is an invalid argument for positionals",
    ".__call__() not defined",
    "cannot have multiple subparser arguments",
    "cannot merge actions - two groups are named %r",
    "conflicting option string: %s",
    "conflicting option strings: %s",
    "conflicting subparser alias: %s",
    "conflicting subparser: %s",
    "dest= is required for options like %r",
    "invalid conflict_resolution value: %r",
    "invalid option string %(option)r: must start with a character %(prefix_chars)r",
    "mutually exclusive arguments must be optional",
    "unexpected option string: %s",
}


def assert_german(text):
    # Groß- und Kleinschreibung zählt: argparse schreibt seine Texte klein,
    # „Argument“ mit großem A ist deutsch.
    for word in ENGLISH:
        assert word not in text, f"englisch: {word!r} in {text!r}"


def run_failing(argv, capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(argv)
    assert excinfo.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert "Traceback" not in err
    assert_german(err)
    return err


@pytest.mark.parametrize(
    "argv, expected",
    [
        (["foo"], "ungültige Auswahl 'foo'"),
        (["models", "--bogus"], "unbekannte Argumente: --bogus"),
        (["models", "überzählig"], "unbekannte Argumente: überzählig"),
        (["models", "--base-url"], "Argument --base-url: erwartet genau einen Wert"),
        (["--bogus"], "unbekannte Argumente: --bogus"),
        (["models", "--all=1"], "nimmt keinen Wert"),
    ],
)
def test_unparsable_call_is_reported_in_german(capsys, argv, expected):
    err = run_failing(argv, capsys)
    lines = err.splitlines()
    assert lines[0].startswith("Aufruf: k-bilder")
    assert lines[-1].startswith("k-bilder")
    assert expected in lines[-1]


@pytest.mark.parametrize("argv", [["--help"], ["models", "--help"], ["-h"]])
def test_help_is_german(capsys, argv):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(argv)
    assert excinfo.value.code == 0
    out, err = capsys.readouterr()
    assert err == ""
    assert out.startswith("Aufruf: k-bilder")
    assert "Optionen:" in out
    assert "diese Hilfe zeigen und beenden" in out
    assert_german(out)


def test_top_level_help_names_version_in_german(capsys):
    assert cli.main([]) == 0
    out = capsys.readouterr().out
    assert "Version ausgeben und beenden" in out
    assert "Unterbefehle:" in out
    assert_german(out)


def test_later_subcommands_inherit_german_texts(capsys):
    # Ein weiterer Unterbefehl am selben Parser, mit Pflichtargumenten,
    # Auswahl, Zahlen und Optionen, die sich ausschließen.
    parser = cli.build_parser()
    subparsers = next(
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    probe = subparsers.add_parser("probe", help="Probe")
    assert isinstance(probe, GermanArgumentParser)
    probe.add_argument("prompt")
    probe.add_argument("--tier", choices=["hoch", "guenstig"])
    probe.add_argument("--n", type=int)
    probe.add_argument("--size", nargs=2)
    group = probe.add_mutually_exclusive_group(required=True)
    group.add_argument("--png", action="store_true")
    group.add_argument("--webp", action="store_true")

    cases = {
        ("probe", "--png"): "diese Argumente fehlen: prompt",
        ("probe", "x", "--png", "--tier", "mittel"): "ungültige Auswahl 'mittel'",
        ("probe", "x", "--png", "--n", "viele"): "ungültiger Wert 'viele'",
        ("probe", "x", "--png", "--size", "1"): "erwartet 2 Werte",
        ("probe", "x", "--png", "--webp"): "nicht zusammen mit dem Argument --png",
        ("probe", "x"): "eines der Argumente --png --webp ist nötig",
    }
    for argv, expected in cases.items():
        with pytest.raises(SystemExit) as excinfo:
            parser.parse_args(list(argv))
        assert excinfo.value.code == 2
        err = capsys.readouterr().err
        assert expected in err
        assert err.splitlines()[0].startswith("Aufruf: k-bilder probe")
        assert_german(err)

    with pytest.raises(SystemExit):
        parser.parse_args(["probe", "--help"])
    out = capsys.readouterr().out
    assert "Argumente:" in out
    assert "Optionen:" in out
    assert_german(out)


def test_translation_table_knows_every_text_of_this_python():
    # Schlägt das nach einem Wechsel der Python-Version fehl, hat argparse neue
    # Texte bekommen: in german_argparse.TRANSLATIONS nachtragen (oder, wenn nur
    # ein Programmierfehler sie auslöst, oben in DEVELOPER_ONLY).
    texts = set()
    for node in ast.walk(ast.parse(inspect.getsource(argparse))):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        if node.func.id == "_":
            candidates = node.args[:1]
        elif node.func.id == "ngettext":
            candidates = node.args[:2]
        else:
            continue
        texts.update(
            arg.value
            for arg in candidates
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
        )
    plural_forms = set(PLURAL_TRANSLATIONS) | {s + "s" for s in PLURAL_TRANSLATIONS}
    unknown = texts - set(TRANSLATIONS) - plural_forms - DEVELOPER_ONLY
    assert not unknown


def test_translation_leaves_argparse_untouched_for_others(capsys):
    original = (getattr(argparse, "_"), getattr(argparse, "ngettext"))
    with pytest.raises(SystemExit):
        cli.main(["foo"])
    capsys.readouterr()
    assert (getattr(argparse, "_"), getattr(argparse, "ngettext")) == original
    plain = argparse.ArgumentParser(prog="fremd")
    with pytest.raises(SystemExit):
        plain.parse_args(["--bogus"])
    assert "unrecognized arguments" in capsys.readouterr().err


def test_unexpected_error_is_one_german_line_without_text(monkeypatch, capsys):
    def broken(args):
        raise RuntimeError("kaputt mit sk-test-GEHEIM-123\nzweite Zeile")

    monkeypatch.setattr(cli, "cmd_models", broken)
    assert cli.main(["models"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("k-bilder: Unerwarteter Fehler (RuntimeError)")
    assert "GEHEIM" not in err
    assert "kaputt" not in err
    assert err.count("\n") == 1
    assert "Traceback" not in err


def test_unexpected_error_while_building_the_parser(monkeypatch, capsys):
    def broken():
        raise ValueError("kaputt")

    monkeypatch.setattr(cli, "build_parser", broken)
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("k-bilder: Unerwarteter Fehler (ValueError)")
    assert err.count("\n") == 1


def test_keyboard_interrupt_is_one_line(monkeypatch, capsys):
    def interrupted(args):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "cmd_models", interrupted)
    assert cli.main(["models"]) == 130
    out, err = capsys.readouterr()
    assert out == ""
    assert err == "k-bilder: abgebrochen\n"


def test_keyboard_interrupt_while_parsing(monkeypatch, capsys):
    def interrupted():
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "build_parser", interrupted)
    assert cli.main([]) == 130
    assert capsys.readouterr().err == "k-bilder: abgebrochen\n"


def test_broken_pipe_inside_command(monkeypatch, capsys):
    def piped(args):
        raise BrokenPipeError

    monkeypatch.setattr(cli, "cmd_models", piped)
    assert cli.main(["models"]) == 141
    assert capsys.readouterr().err == ""


@pytest.mark.skipif(os.name != "posix", reason="braucht eine POSIX-Pipe")
@pytest.mark.parametrize("argv", [["--help"], [], ["--version"]])
def test_closed_pipe_behind_stdout_ends_quietly(argv):
    # Echter Prozess: Der Fehler käme sonst erst beim Ende des Interpreters,
    # als „Exception ignored … BrokenPipeError“ mit Exit-Code 120.
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        result = subprocess.run(
            [sys.executable, "-m", "k_bilder.cli", *argv],
            stdout=write_end,
            stderr=subprocess.PIPE,
            timeout=60,
        )
    finally:
        os.close(write_end)
    assert result.returncode == 141
    assert result.stderr == b""


def test_stdout_that_cannot_encode_german_does_not_fail():
    env = dict(os.environ, PYTHONIOENCODING="ascii")
    result = subprocess.run(
        [sys.executable, "-m", "k_bilder.cli", "--help"],
        capture_output=True,
        env=env,
        timeout=60,
    )
    assert result.returncode == 0
    assert result.stdout.startswith(b"Aufruf: k-bilder")
    assert b"Traceback" not in result.stderr


def test_config_error_with_control_characters_stays_one_line(write_config, capsys):
    write_config('"a\\nb\\u001b[31m" = 1\n')
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("k-bilder: Unbekannte Schlüssel")
    assert err.count("\n") == 1
    assert "\x1b" not in err


def test_tier_name_with_line_break_stays_one_line(write_config, monkeypatch, capsys):
    from types import SimpleNamespace

    from k_bilder import api

    write_config('[tiers."zwei\\nzeilen"]\nmodel = "gpt-image-x"\nquality = "low"\n')
    ids = ["gpt-image-x"]
    client = SimpleNamespace(
        api_key="sk-test-GEHEIM-123",
        models=SimpleNamespace(list=lambda: [SimpleNamespace(id=i) for i in ids]),
    )
    monkeypatch.setattr(api, "create_client", lambda config, key=None: client)
    assert cli.main(["models"]) == 0
    out, err = capsys.readouterr()
    assert out == "gpt-image-x  [Stufe zwei zeilen]\n"
    assert all(line.startswith("Warnung: ") for line in err.splitlines())


@pytest.mark.parametrize(
    "text, expected",
    [
        ("eine\nzweite\r\nZeile", "eine zweite Zeile"),
        ("  Rand\t und \x1b[31m Farbe\x00 ", "Rand und [31m Farbe"),
        ("Trenner hier", "Trenner hier"),
        ("kaputt\udcff", "kaputt"),
        ("„Umlaute“ bleiben: äöüß", "„Umlaute“ bleiben: äöüß"),
    ],
)
def test_one_line(text, expected):
    assert one_line(text) == expected


class _FullStdout:
    """stdout, dessen Schreiben scheitert wie auf einer vollen Platte."""

    def write(self, text):
        return len(text)

    def flush(self):
        raise OSError(errno.ENOSPC, "No space left on device")

    def fileno(self):
        raise ValueError("kein Dateideskriptor")


def test_stdout_that_cannot_be_written_is_one_line(monkeypatch, capsys):
    monkeypatch.setattr(cli, "cmd_models", lambda args: 0)
    monkeypatch.setattr(sys, "stdout", _FullStdout())
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("k-bilder: Die Ausgabe ließ sich nicht schreiben: ")
    assert err.count("\n") == 1
    assert "Traceback" not in err
