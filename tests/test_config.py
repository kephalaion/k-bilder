import os

import pytest

from k_bilder import config as config_module
from k_bilder.config import Tier, _toml_position, config_path, load_config
from k_bilder.errors import ConfigError


def test_missing_file_gives_defaults(tmp_path):
    config = load_config()
    assert config.path == tmp_path / "config" / "k-bilder" / "config.toml"
    assert not config.path.exists()
    assert config.key_command is None
    assert config.base_url is None
    assert config.default_tier == "hoch"
    assert config.limit_usd == 108
    assert config.tiers == {
        "hoch": Tier(model="gpt-image-2.6-sunburst", quality="high"),
        "guenstig": Tier(model="gpt-image-2.6-flare", quality="low"),
    }


def test_path_without_xdg_is_under_home(monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert config_path() == tmp_path / ".config" / "k-bilder" / "config.toml"


def test_file_overrides_defaults(write_config):
    write_config(
        """
key_command = "basisakte MySQLOpenAI"
base_url = "http://datei.example/v1"
default_tier = "guenstig"
limit_usd = 12.5

[tiers.hoch]
model = "anderes-modell"
"""
    )
    config = load_config()
    assert config.key_command == "basisakte MySQLOpenAI"
    assert config.base_url == "http://datei.example/v1"
    assert config.default_tier == "guenstig"
    assert config.limit_usd == 12.5
    # Nur model ist überschrieben; quality bleibt der Standard der Stufe.
    assert config.tiers["hoch"] == Tier(model="anderes-modell", quality="high")
    assert config.tiers["guenstig"] == Tier(model="gpt-image-2.6-flare", quality="low")


def test_precedence_flag_over_env_over_file(write_config, monkeypatch):
    write_config('base_url = "http://datei.example/v1"\n')
    assert load_config().base_url == "http://datei.example/v1"

    monkeypatch.setenv("OPENAI_BASE_URL", "http://umgebung.example/v1")
    assert load_config().base_url == "http://umgebung.example/v1"
    assert load_config(overrides={"base_url": None}).base_url == "http://umgebung.example/v1"

    config = load_config(overrides={"base_url": "http://flag.example/v1"})
    assert config.base_url == "http://flag.example/v1"


def test_env_over_default_without_file(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://umgebung.example/v1")
    assert load_config().base_url == "http://umgebung.example/v1"


@pytest.mark.parametrize(
    "text, key",
    [
        ("limit_usd = \"viel\"\n", "limit_usd"),
        ("limit_usd = true\n", "limit_usd"),
        ("key_command = 5\n", "key_command"),
        ("base_url = [\"a\"]\n", "base_url"),
        ("default_tier = 1\n", "default_tier"),
        ("tiers = \"hoch\"\n", "tiers"),
        ("[tiers]\nhoch = \"x\"\n", "tiers.hoch"),
        ("[tiers.hoch]\nmodel = 3\n", "tiers.hoch.model"),
        ("[tiers.guenstig]\nquality = false\n", "tiers.guenstig.quality"),
    ],
)
def test_wrong_type_names_the_key(write_config, text, key):
    path = write_config(text)
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    message = str(excinfo.value)
    assert "Falscher Typ" in message
    assert f" {key} " in message
    assert str(path) in message


@pytest.mark.parametrize(
    "text, key",
    [
        ("modell = \"x\"\n", "modell"),
        ("[tiers.hoch]\nqualitaet = \"high\"\n", "tiers.hoch.qualitaet"),
    ],
)
def test_unknown_key_is_named(write_config, text, key):
    write_config(text)
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    assert "Unbekannte Schlüssel" in str(excinfo.value)
    assert key in str(excinfo.value)


def test_new_tier_needs_model_and_quality(write_config):
    write_config('[tiers.mittel]\nmodel = "m"\n')
    with pytest.raises(ConfigError, match="tiers.mittel.quality"):
        load_config()

    write_config('[tiers.mittel]\nmodel = "m"\nquality = "medium"\n')
    assert load_config().tiers["mittel"] == Tier(model="m", quality="medium")


def test_default_tier_must_exist(write_config):
    write_config('default_tier = "mittel"\n')
    with pytest.raises(ConfigError, match="default_tier"):
        load_config()


def test_negative_limit(write_config):
    write_config("limit_usd = -1\n")
    with pytest.raises(ConfigError, match="limit_usd"):
        load_config()


def test_invalid_toml(write_config):
    path = write_config("das ist kein toml\n")
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    assert str(path) in str(excinfo.value)


def _env(extra):
    """Umgebung des Tests: nur das Konfigurationsverzeichnis und `extra`."""
    import os

    return {"XDG_CONFIG_HOME": os.environ["XDG_CONFIG_HOME"], **extra}


@pytest.mark.parametrize("value", ["http://umgebung.example/v1\r", "  http://umgebung.example/v1\r\n"])
def test_base_url_variable_is_stripped(value):
    config = load_config(env=_env({"OPENAI_BASE_URL": value}))
    assert config.base_url == "http://umgebung.example/v1"


def test_base_url_flag_is_stripped():
    config = load_config(overrides={"base_url": "http://flag.example/v1\r"}, env=_env({}))
    assert config.base_url == "http://flag.example/v1"


def test_blank_base_url_variable_and_flag_count_as_unset(write_config):
    write_config('base_url = "http://datei.example/v1"\n')
    config = load_config(overrides={"base_url": " \t"}, env=_env({"OPENAI_BASE_URL": "  \r"}))
    assert config.base_url == "http://datei.example/v1"


@pytest.mark.parametrize(
    "value",
    ["http://a\rb.example/v1", "http://a.example/\x00v1", "localhost:4000/v1",
     "ftp://a.example/v1", "http:///v1", "http://a.example:port/v1", "http://[::1/v1"],
)
def test_invalid_base_url_is_config_error(value):
    with pytest.raises(ConfigError) as excinfo:
        load_config(env=_env({"OPENAI_BASE_URL": value}))
    message = str(excinfo.value)
    assert message.startswith("Ungültige Basis-URL aus der Umgebungsvariable OPENAI_BASE_URL")
    assert "\r" not in message and "\x00" not in message


def test_invalid_base_url_in_file_names_the_file(write_config):
    path = write_config('base_url = "kein-url"\n')
    with pytest.raises(ConfigError) as excinfo:
        load_config(env=_env({}))
    assert f"base_url in {path}" in str(excinfo.value)


def test_invalid_toml_names_position_in_german(write_config):
    path = write_config('limit_usd = 5\nbase_url = "offen\n')
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    message = str(excinfo.value)
    assert message.startswith(f"Konfiguration {path} ist kein gültiges TOML (Zeile 2, Spalte ")
    assert "offen" not in message
    assert "\n" not in message


def test_file_that_is_not_utf8(write_config):
    path = write_config("")
    path.write_bytes(b'base_url = "\xff\xfe"\n')
    with pytest.raises(ConfigError, match="nicht in UTF-8 kodiert"):
        load_config()


def test_file_with_bom_is_read(write_config):
    path = write_config("")
    path.write_bytes(b"\xef\xbb\xbflimit_usd = 5\n")
    assert load_config().limit_usd == 5.0


def test_path_that_is_a_directory(write_config):
    path = write_config("")
    path.unlink()
    path.mkdir()
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    assert str(excinfo.value) == f"Konfiguration {path} ist nicht lesbar: ist ein Verzeichnis"


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="braucht POSIX-Rechte und einen Nutzer, der nicht root ist",
)
def test_unreadable_file(write_config):
    path = write_config("limit_usd = 5\n")
    path.chmod(0o000)
    try:
        with pytest.raises(ConfigError) as excinfo:
            load_config()
    finally:
        path.chmod(0o644)
    assert str(excinfo.value) == f"Konfiguration {path} ist nicht lesbar: keine Berechtigung"


@pytest.mark.parametrize("value", ["inf", "-inf", "nan"])
def test_limit_must_be_finite(write_config, value):
    write_config(f"limit_usd = {value}\n")
    with pytest.raises(ConfigError, match="limit_usd muss eine endliche Zahl sein"):
        load_config()


@pytest.mark.parametrize("value", ['""', '"   "'])
def test_empty_tier_value_is_named(write_config, value):
    write_config(f"[tiers.hoch]\nmodel = {value}\n")
    with pytest.raises(ConfigError, match="tiers.hoch.model darf nicht leer sein"):
        load_config()


@pytest.mark.parametrize(
    "text, key",
    [
        ("tiers = [1, 2]\n", "tiers"),
        ("[[tiers.hoch]]\nmodel = \"x\"\n", "tiers.hoch"),
        ("limit_usd = 2026-12-11\n", "limit_usd"),
        ("[key_command]\nx = 1\n", "key_command"),
    ],
)
def test_more_wrong_types_name_the_key(write_config, text, key):
    write_config(text)
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    assert "Falscher Typ" in str(excinfo.value)
    assert f" {key} " in str(excinfo.value)


@pytest.mark.parametrize(
    "value",
    ["http://a b.example/v1", "http://a b.example/v1", "http://a b.example/v1"],
)
def test_base_url_with_whitespace_inside_is_rejected(value):
    with pytest.raises(ConfigError) as excinfo:
        load_config(overrides={"base_url": value})
    assert "Leerraum oder Steuerzeichen" in str(excinfo.value)
    assert "example" not in str(excinfo.value)


def test_home_that_cannot_be_determined(monkeypatch):
    from pathlib import Path

    def no_home():
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", staticmethod(no_home))
    with pytest.raises(ConfigError, match="Heimatverzeichnis"):
        config_path({})


def test_relative_xdg_config_home_counts_as_unset(monkeypatch, tmp_path):
    # Die XDG-Spezifikation verlangt einen absoluten Pfad.
    monkeypatch.setenv("HOME", str(tmp_path))
    path = config_path({"XDG_CONFIG_HOME": "relativ/konfig"})
    assert path == tmp_path / ".config" / "k-bilder" / "config.toml"


def test_too_deeply_nested_toml_is_config_error(write_config, monkeypatch):
    path = write_config("limit_usd = 5\n")

    def too_deep(text):
        raise RecursionError

    monkeypatch.setattr(config_module.tomllib, "loads", too_deep)
    with pytest.raises(ConfigError) as excinfo:
        load_config()
    assert str(excinfo.value) == (
        f"Konfiguration {path} ist kein gültiges TOML (zu tief verschachtelt)"
    )


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Invalid value (at end of document)", " (am Ende der Datei)"),
        ("Invalid value (at line 3, column 7)", " (Zeile 3, Spalte 7)"),
        ("Etwas ganz anderes", ""),
    ],
)
def test_toml_position_from_parser_text(message, expected):
    assert _toml_position(ValueError(message)) == expected
