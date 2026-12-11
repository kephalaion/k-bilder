import sys
from pathlib import Path

import pytest

from k_bilder.config import load_config
from k_bilder.errors import KeyNotFoundError
from k_bilder.key import check_key, find_key, parse_command_output

SECRET = "sk-test-GEHEIM-123"


def command_printing(tmp_path, output: str, exit_code: int = 0) -> str:
    """key_command, das `output` ausgibt — ein kleines Python-Skript, ohne Shell."""
    script = tmp_path / "print_key.py"
    script.write_text(
        f"import sys\nsys.stdout.write({output!r})\nsys.exit({exit_code})\n",
        encoding="utf-8",
    )
    return f'"{sys.executable}" "{script}"'


def config_with_command(write_config, command: str):
    write_config(f"key_command = '{command}'\n")
    return load_config()


def test_environment_variable(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    assert find_key(load_config()) == SECRET


def test_dotenv_in_working_directory():
    Path(".env").write_text(f"ANDERES=1\nOPENAI_API_KEY={SECRET}\n", encoding="utf-8")
    assert find_key(load_config()) == SECRET


@pytest.mark.parametrize(
    "line",
    [
        f'OPENAI_API_KEY="{SECRET}"',
        f"OPENAI_API_KEY='{SECRET}'",
        f"export OPENAI_API_KEY={SECRET}",
        f"OPENAI_API_KEY = {SECRET}",
        f"OPENAI_API_KEY={SECRET} # Kommentar",
        f'OPENAI_API_KEY="{SECRET}" # Kommentar',
        f"OPENAI_API_KEY='{SECRET}' # Kommentar",
        f'OPENAI_API_KEY="{SECRET}"# Kommentar',
        f"OPENAI_API_KEY={SECRET}\t# Kommentar",
        f"OPENAI_API_KEY={SECRET} \t # Kommentar",
        f'OPENAI_API_KEY="{SECRET}"\t# Kommentar',
        f"export\tOPENAI_API_KEY={SECRET}",
        f"\tOPENAI_API_KEY\t=\t{SECRET}\t",
    ],
)
def test_dotenv_forms(line):
    Path(".env").write_text(f"# Kommentar\n{line}\n", encoding="utf-8")
    assert find_key(load_config()) == SECRET


def test_dotenv_with_bom():
    Path(".env").write_text(f"OPENAI_API_KEY={SECRET}\n", encoding="utf-8-sig")
    assert find_key(load_config()) == SECRET


def test_dotenv_with_bom_in_later_line():
    Path(".env").write_text(f"ANDERES=1\n\ufeffOPENAI_API_KEY={SECRET}\n", encoding="utf-8")
    assert find_key(load_config()) == SECRET


def test_dotenv_hash_inside_value_is_kept():
    Path(".env").write_text("OPENAI_API_KEY=sk-a#b\n", encoding="utf-8")
    assert find_key(load_config()) == "sk-a#b"


def test_dotenv_only_comment_as_value_is_no_key():
    Path(".env").write_text("OPENAI_API_KEY= # noch eintragen\n", encoding="utf-8")
    with pytest.raises(KeyNotFoundError):
        find_key(load_config())


def test_environment_variable_with_bom(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "\ufeff" + SECRET)
    assert find_key(load_config()) == SECRET


@pytest.mark.parametrize(
    "output",
    [
        f"\ufeffOPENAI_API_KEY={SECRET}\r\n",
        f"\ufeff{SECRET}\r\n",
        f"OPENAI_API_KEY={SECRET}\t# Kommentar\n",
    ],
)
def test_key_command_with_bom_or_tab_comment(tmp_path, write_config, output):
    script = tmp_path / "print_bytes.py"
    script.write_text(
        f"import sys\nsys.stdout.buffer.write({output.encode('utf-8')!r})\n",
        encoding="utf-8",
    )
    config = config_with_command(write_config, f'"{sys.executable}" "{script}"')
    assert find_key(config) == SECRET


def test_key_command_assignment_with_quotes_and_comment(tmp_path, write_config):
    config = config_with_command(
        write_config,
        command_printing(tmp_path, f'OPENAI_API_KEY="{SECRET}" # Kommentar\n'),
    )
    assert find_key(config) == SECRET


def test_key_command_bare_key(tmp_path, write_config):
    config = config_with_command(write_config, command_printing(tmp_path, SECRET + "\n"))
    assert find_key(config) == SECRET


def test_key_command_assignment_line(tmp_path, write_config):
    config = config_with_command(
        write_config, command_printing(tmp_path, f"OPENAI_API_KEY={SECRET}\n")
    )
    assert find_key(config) == SECRET


def test_key_command_assignment_with_quotes(tmp_path, write_config):
    config = config_with_command(
        write_config, command_printing(tmp_path, f'OPENAI_API_KEY="{SECRET}"\n')
    )
    assert find_key(config) == SECRET


def test_order_environment_before_dotenv_before_command(tmp_path, write_config, monkeypatch):
    config = config_with_command(write_config, command_printing(tmp_path, "sk-kommando\n"))
    assert find_key(config) == "sk-kommando"

    Path(".env").write_text("OPENAI_API_KEY=sk-dotenv\n", encoding="utf-8")
    assert find_key(config) == "sk-dotenv"

    monkeypatch.setenv("OPENAI_API_KEY", "sk-umgebung")
    assert find_key(config) == "sk-umgebung"


def test_empty_environment_variable_counts_as_unset(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "  ")
    Path(".env").write_text(f"OPENAI_API_KEY={SECRET}\n", encoding="utf-8")
    assert find_key(load_config()) == SECRET


def test_no_key_names_all_sources_and_config_path():
    config = load_config()
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(config)
    message = str(excinfo.value)
    assert "Umgebungsvariable OPENAI_API_KEY" in message
    assert str(Path.cwd() / ".env") in message
    assert "key_command" in message
    assert str(config.path) in message
    assert "\n" not in message


def test_failing_command_does_not_leak_output(tmp_path, write_config):
    config = config_with_command(
        write_config, command_printing(tmp_path, SECRET + "\n", exit_code=3)
    )
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(config)
    assert "Exit-Code 3" in str(excinfo.value)
    assert SECRET not in str(excinfo.value)


def test_command_without_usable_output(tmp_path, write_config):
    config = config_with_command(
        write_config, command_printing(tmp_path, "Zeile eins\nZeile zwei\n")
    )
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(config)
    assert "hat keinen Key ausgegeben" in str(excinfo.value)
    assert "Zeile eins" not in str(excinfo.value)


def test_missing_program(write_config):
    config = config_with_command(write_config, "gibt-es-nicht-k-bilder-test")
    with pytest.raises(KeyNotFoundError, match="wurde nicht gefunden"):
        find_key(config)


@pytest.mark.parametrize(
    "output, expected",
    [
        ("sk-abc\n", "sk-abc"),
        ("  'sk-abc'  \n", "sk-abc"),
        ("OPENAI_API_KEY=sk-abc\n", "sk-abc"),
        ("Hinweis\nOPENAI_API_KEY='sk-abc'\n", "sk-abc"),
        ("export OPENAI_API_KEY=\"sk-abc\"\n", "sk-abc"),
        ("", None),
        ("OPENAI_API_KEY=\n", None),
        ("ANDERES=wert\n", None),
        ("zwei worte\n", None),
        ("zwei\tworte\n", None),
        ("sk-abc\t# K\n", None),
        ("\ufeffsk-abc\n", "sk-abc"),
        ("\ufeffOPENAI_API_KEY=sk-abc\n", "sk-abc"),
        ("OPENAI_API_KEY=sk-abc\t# K\n", "sk-abc"),
        ("OPENAI_API_KEY=sk-abc\t\n", "sk-abc"),
        ("OPENAI_API_KEY=#nur Kommentar\n", None),
    ],
)
def test_parse_command_output(output, expected):
    assert parse_command_output(output) == expected


@pytest.mark.parametrize(
    "value",
    [
        "sk-fakeSECRET\nzweite-zeile",
        "sk-fake\rSECRET",
        "sk-fake\x00SECRET",
        "sk-fake\x1bSECRET",
        "sk-fake\tSECRET",
        "sk-fake SECRET",
        "sk-fake\x7fSECRET",
        "sk-fäke-SECRET",
        "sk-fake\u2028SECRET",
    ],
)
def test_key_with_control_characters_is_rejected_without_leak(value):
    env = {"OPENAI_API_KEY": value}
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(load_config(), env=env)
    message = str(excinfo.value)
    assert "Umgebungsvariable OPENAI_API_KEY" in message
    assert "SECRET" not in message
    assert "sk-f" not in message
    assert "zweite" not in message
    assert message.isprintable()


def test_key_with_control_character_in_dotenv_is_rejected():
    Path(".env").write_text("OPENAI_API_KEY=sk-fake\x1bSECRET\n", encoding="utf-8")
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(load_config())
    assert str(Path.cwd() / ".env") in str(excinfo.value)
    assert "SECRET" not in str(excinfo.value)


def test_key_with_control_character_from_command_is_rejected(tmp_path, write_config):
    config = config_with_command(
        write_config, command_printing(tmp_path, "OPENAI_API_KEY=sk-fake\x00SECRET\n")
    )
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(config)
    assert "key_command" in str(excinfo.value)
    assert "SECRET" not in str(excinfo.value)


def test_broken_key_does_not_fall_through_to_next_source(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake\nSECRET")
    Path(".env").write_text(f"OPENAI_API_KEY={SECRET}\n", encoding="utf-8")
    with pytest.raises(KeyNotFoundError, match="unbrauchbar"):
        find_key(load_config())


def test_check_key_accepts_visible_ascii():
    key = "sk-proj-Ab_9-xyz.~+/=!#$%&*^`|{}"
    assert check_key(key, "dem Test") == key


def test_command_timeout(write_config, monkeypatch):
    from k_bilder import key as key_module

    monkeypatch.setattr(key_module, "KEY_COMMAND_TIMEOUT_S", 0.2)
    command = f'"{sys.executable}" -c "import time; time.sleep(30)"'
    config = config_with_command(write_config, command)
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(config)
    message = str(excinfo.value)
    assert "hat nach 0.2 s nicht geantwortet" in message
    assert str(config.path) in message
    assert "sleep" not in message


def test_command_timeout_does_not_leak_partial_output(tmp_path, write_config, monkeypatch):
    from k_bilder import key as key_module

    monkeypatch.setattr(key_module, "KEY_COMMAND_TIMEOUT_S", 0.5)
    script = tmp_path / "slow.py"
    script.write_text(
        f"import sys, time\nsys.stdout.write({SECRET!r})\nsys.stdout.flush()\ntime.sleep(30)\n",
        encoding="utf-8",
    )
    config = config_with_command(write_config, f'"{sys.executable}" "{script}"')
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(config)
    assert "nicht geantwortet" in str(excinfo.value)
    assert SECRET not in str(excinfo.value)


@pytest.mark.skipif(sys.platform == "win32", reason="Ausführungsrecht gibt es nur unter POSIX")
def test_command_that_cannot_be_started(tmp_path, write_config):
    program = tmp_path / "nicht-ausfuehrbar"
    program.write_text("kein Programm\n", encoding="utf-8")
    program.chmod(0o644)
    config = config_with_command(write_config, f'"{program}"')
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(config)
    message = str(excinfo.value)
    assert "lässt sich nicht starten: keine Berechtigung" in message
    assert str(config.path) in message


def test_command_start_fails_with_unknown_os_error(write_config, monkeypatch):
    import subprocess

    def failing(*args, **kwargs):
        raise OSError(9999, f"strange failure {SECRET}")

    monkeypatch.setattr(subprocess, "run", failing)
    config = config_with_command(write_config, "irgendein-programm")
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(config)
    message = str(excinfo.value)
    assert "lässt sich nicht starten: Betriebssystemfehler 9999" in message
    assert SECRET not in message
    assert "strange" not in message


@pytest.mark.parametrize("command", ['programm "offen', "programm 'offen", "programm \\"])
def test_command_that_cannot_be_split(write_config, command):
    write_config(f"key_command = '''{command}'''\n")
    config = load_config()
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(config)
    message = str(excinfo.value)
    assert "lässt sich nicht in Wörter zerlegen" in message
    assert str(config.path) in message
    assert "offen" not in message
    assert "quotation" not in message


def test_key_written_as_command_is_not_quoted(write_config):
    # Wer den Key selbst statt eines Kommandos einträgt, liest ihn nicht in der Meldung.
    config = config_with_command(write_config, SECRET)
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(config)
    assert "wurde nicht gefunden" in str(excinfo.value)
    assert SECRET not in str(excinfo.value)


def test_command_with_nul_byte(write_config):
    write_config('key_command = "programm a\\u0000b"\n')
    with pytest.raises(KeyNotFoundError, match="lässt sich nicht starten"):
        find_key(load_config())


def test_blank_command_counts_as_unset(write_config):
    write_config('key_command = "   "\n')
    with pytest.raises(KeyNotFoundError, match="nicht gesetzt"):
        find_key(load_config())


@pytest.mark.skipif(
    sys.platform == "win32" or getattr(__import__("os"), "geteuid", lambda: 1)() == 0,
    reason="braucht POSIX-Rechte und einen Nutzer, der nicht root ist",
)
def test_unreadable_dotenv_is_reported_not_skipped(tmp_path, write_config):
    dotenv = Path(".env")
    dotenv.write_text(f"OPENAI_API_KEY={SECRET}\n", encoding="utf-8")
    dotenv.chmod(0o000)
    # Die nächste Quelle hätte einen Key; sie darf nicht still gewinnen.
    config = config_with_command(write_config, command_printing(tmp_path, "sk-anderer\n"))
    try:
        with pytest.raises(KeyNotFoundError) as excinfo:
            find_key(config)
    finally:
        dotenv.chmod(0o644)
    message = str(excinfo.value)
    assert str(Path.cwd() / ".env") in message
    assert "ist nicht lesbar: keine Berechtigung" in message
    assert "\n" not in message


def test_dotenv_that_is_a_directory_counts_as_missing(monkeypatch):
    Path(".env").mkdir()
    with pytest.raises(KeyNotFoundError, match="Kein API-Key gefunden"):
        find_key(load_config())


def test_missing_working_directory_skips_dotenv(tmp_path, monkeypatch, write_config):
    gone = tmp_path / "weg"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(load_config())
    assert "das Verzeichnis gibt es nicht mehr" in str(excinfo.value)

    config = config_with_command(write_config, command_printing(tmp_path, SECRET))
    monkeypatch.chdir(tmp_path)
    assert find_key(config) == SECRET


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be"])
def test_dotenv_in_utf16_with_bom(encoding):
    text = f"OPENAI_API_KEY={SECRET}\r\n"
    bom = {"utf-16-le": b"\xff\xfe", "utf-16-be": b"\xfe\xff"}.get(encoding, b"")
    Path(".env").write_bytes(bom + text.encode(encoding))
    assert find_key(load_config()) == SECRET


def test_dotenv_with_invalid_bytes_is_rejected_without_leak():
    Path(".env").write_bytes(b"OPENAI_API_KEY=sk-fake\xff\xfeGEHEIM\n")
    with pytest.raises(KeyNotFoundError) as excinfo:
        find_key(load_config())
    assert "unbrauchbar" in str(excinfo.value)
    assert "GEHEIM" not in str(excinfo.value)


@pytest.mark.parametrize("value", [f'"{SECRET}"', f"'{SECRET}'", f' "{SECRET}" \r'])
def test_environment_variable_with_quotes(monkeypatch, value):
    monkeypatch.setenv("OPENAI_API_KEY", value)
    assert find_key(load_config()) == SECRET
