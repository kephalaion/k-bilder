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
    with pytest.raises(KeyNotFoundError, match="nicht gefunden"):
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
