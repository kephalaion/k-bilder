"""Konfiguration: eine Datei je Rechner, zusammengeführt mit den Standards.

Vorrang: Flag vor Umgebungsvariable vor Datei vor eingebautem Standard.
"""

from __future__ import annotations

import math
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

from .errors import ConfigError, os_reason

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - hängt von der Python-Version ab
    import tomli as tomllib

ENV_BASE_URL = "OPENAI_BASE_URL"

DEFAULT_TIERS: dict[str, dict[str, str]] = {
    "hoch": {"model": "gpt-image-2.6-sunburst", "quality": "high"},
    "guenstig": {"model": "gpt-image-2.6-flare", "quality": "low"},
}
DEFAULT_TIER = "hoch"
DEFAULT_LIMIT_USD = 108.0

_TOP_LEVEL_KEYS = {"key_command", "base_url", "tiers", "default_tier", "limit_usd"}
_TIER_KEYS = {"model", "quality"}


@dataclass(frozen=True)
class Tier:
    model: str
    quality: str


@dataclass(frozen=True)
class Config:
    path: Path
    key_command: str | None = None
    base_url: str | None = None
    tiers: dict[str, Tier] = field(default_factory=dict)
    default_tier: str = DEFAULT_TIER
    limit_usd: float = DEFAULT_LIMIT_USD


def config_path(env: Mapping[str, str] | None = None) -> Path:
    """Pfad der Konfigurationsdatei; beachtet XDG_CONFIG_HOME."""
    env = os.environ if env is None else env
    xdg = env.get("XDG_CONFIG_HOME", "")
    # Die XDG-Spezifikation verlangt einen absoluten Pfad; ein relativer Wert
    # gilt als nicht gesetzt.
    if xdg and Path(xdg).is_absolute():
        base = Path(xdg)
    else:
        try:
            base = Path.home() / ".config"
        except RuntimeError:
            raise ConfigError(
                "Das Heimatverzeichnis lässt sich nicht bestimmen; "
                "setze HOME oder XDG_CONFIG_HOME."
            ) from None
    return base / "k-bilder" / "config.toml"


def load_config(
    overrides: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
) -> Config:
    """Lädt die Konfiguration.

    `overrides` sind die Werte aus Flags der Kommandozeile (derzeit `base_url`);
    ein Wert `None` heißt: Flag nicht gesetzt.
    """
    env = os.environ if env is None else env
    path = config_path(env)
    data = _read_file(path)

    unknown = sorted(set(data) - _TOP_LEVEL_KEYS)
    if unknown:
        raise ConfigError(
            f"Unbekannte Schlüssel in {path}: {', '.join(unknown)}"
        )

    key_command = _optional_str(data, "key_command", path)
    base_url = _optional_str(data, "base_url", path)
    default_tier = _optional_str(data, "default_tier", path) or DEFAULT_TIER
    limit_usd = _limit(data, path)
    tiers = _tiers(data, path)

    if default_tier not in tiers:
        raise ConfigError(
            f"default_tier in {path} nennt die Stufe '{default_tier}', die es nicht gibt "
            f"(vorhanden: {', '.join(sorted(tiers))})"
        )

    base_url_source = f"base_url in {path}"
    # Wie der Wert aus der Datei werden Variable und Flag von Leerraum am Rand
    # befreit (etwa ein \r aus einer Datei mit Windows-Zeilenenden); ein Wert
    # nur aus Leerraum gilt als nicht gesetzt.
    env_base_url = (env.get(ENV_BASE_URL) or "").strip()
    if env_base_url:
        base_url = env_base_url
        base_url_source = f"der Umgebungsvariable {ENV_BASE_URL}"
    flag_base_url = overrides.get("base_url") if overrides else None
    if isinstance(flag_base_url, str) and flag_base_url.strip():
        base_url = flag_base_url.strip()
        base_url_source = "--base-url"
    if base_url is not None:
        _check_base_url(base_url, base_url_source)

    return Config(
        path=path,
        key_command=key_command,
        base_url=base_url,
        tiers=tiers,
        default_tier=default_tier,
        limit_usd=limit_usd,
    )


def _check_base_url(value: str, source: str) -> None:
    """Weist eine Basis-URL zurück, aus der kein Client entstehen kann.

    Die Meldung nennt die Quelle, nicht den Wert: Eine URL kann Zugangsdaten
    tragen, und ein Wert mit Steuerzeichen bräche die einzeilige Meldung.
    """
    reason = None
    if any(not char.isprintable() or char.isspace() for char in value):
        reason = "sie enthält Leerraum oder Steuerzeichen"
    else:
        try:
            parts = urlsplit(value)
            parts.port  # wirft ValueError bei einem Port, der keine Zahl ist
        except ValueError:
            reason = "sie lässt sich nicht als URL lesen"
        else:
            if parts.scheme not in ("http", "https"):
                reason = "sie muss mit http:// oder https:// beginnen"
            elif not parts.hostname:
                reason = "ihr fehlt der Rechnername"
    if reason is not None:
        raise ConfigError(f"Ungültige Basis-URL aus {source}: {reason}")


def _read_file(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ConfigError(f"Konfiguration {path} ist nicht lesbar: {os_reason(exc)}") from exc
    try:
        # utf-8-sig: Ein BOM am Dateianfang (Windows-Editoren) ist kein TOML.
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ConfigError(f"Konfiguration {path} ist nicht in UTF-8 kodiert") from None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        # Der Text des Parsers ist englisch; die Meldung nennt nur die Stelle.
        raise ConfigError(
            f"Konfiguration {path} ist kein gültiges TOML{_toml_position(exc)}"
        ) from None
    except RecursionError:
        raise ConfigError(
            f"Konfiguration {path} ist kein gültiges TOML (zu tief verschachtelt)"
        ) from None


def _toml_position(exc: Exception) -> str:
    """Fehlerstelle als ` (Zeile x, Spalte y)`, soweit der Parser sie nennt."""
    line, column = getattr(exc, "lineno", None), getattr(exc, "colno", None)
    if not (isinstance(line, int) and isinstance(column, int)):
        match = re.search(r"at line (\d+), column (\d+)", str(exc))
        if match is None:
            if "at end of document" in str(exc):
                return " (am Ende der Datei)"
            return ""
        line, column = int(match.group(1)), int(match.group(2))
    return f" (Zeile {line}, Spalte {column})"


def _optional_str(data: Mapping[str, Any], key: str, path: Path) -> str | None:
    if key not in data:
        return None
    value = data[key]
    if not isinstance(value, str):
        raise ConfigError(
            f"Falscher Typ in {path}: {key} muss eine Zeichenkette sein, "
            f"ist aber {_type_name(value)}"
        )
    return value.strip() or None


def _limit(data: Mapping[str, Any], path: Path) -> float:
    if "limit_usd" not in data:
        return DEFAULT_LIMIT_USD
    value = data["limit_usd"]
    # bool ist in Python eine Unterklasse von int und wäre sonst eine gültige Zahl.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(
            f"Falscher Typ in {path}: limit_usd muss eine Zahl sein, "
            f"ist aber {_type_name(value)}"
        )
    if not math.isfinite(value):
        # TOML kennt inf und nan; als Limit taugt keines von beiden.
        raise ConfigError(f"Falscher Wert in {path}: limit_usd muss eine endliche Zahl sein")
    if value < 0:
        raise ConfigError(f"Falscher Wert in {path}: limit_usd darf nicht negativ sein")
    return float(value)


def _tiers(data: Mapping[str, Any], path: Path) -> dict[str, Tier]:
    merged = {name: dict(values) for name, values in DEFAULT_TIERS.items()}
    tiers = data.get("tiers", {})
    if not isinstance(tiers, dict):
        raise ConfigError(
            f"Falscher Typ in {path}: tiers muss eine Tabelle sein, "
            f"ist aber {_type_name(tiers)}"
        )
    for name, values in tiers.items():
        if not isinstance(values, dict):
            raise ConfigError(
                f"Falscher Typ in {path}: tiers.{name} muss eine Tabelle sein, "
                f"ist aber {_type_name(values)}"
            )
        unknown = sorted(set(values) - _TIER_KEYS)
        if unknown:
            raise ConfigError(
                f"Unbekannte Schlüssel in {path}: "
                + ", ".join(f"tiers.{name}.{key}" for key in unknown)
            )
        for key, value in values.items():
            if not isinstance(value, str):
                raise ConfigError(
                    f"Falscher Typ in {path}: tiers.{name}.{key} muss eine "
                    f"Zeichenkette sein, ist aber {_type_name(value)}"
                )
            if not value.strip():
                raise ConfigError(
                    f"Falscher Wert in {path}: tiers.{name}.{key} darf nicht leer sein"
                )
        merged.setdefault(name, {}).update({k: v.strip() for k, v in values.items()})
    result = {}
    for name, values in merged.items():
        missing = sorted(_TIER_KEYS - set(values))
        if missing:
            raise ConfigError(
                f"Unvollständige Stufe in {path}: es fehlt "
                + ", ".join(f"tiers.{name}.{key}" for key in missing)
            )
        result[name] = Tier(model=values["model"], quality=values["quality"])
    return result


def _type_name(value: Any) -> str:
    names = {
        bool: "ein Wahrheitswert",
        int: "eine Ganzzahl",
        float: "eine Kommazahl",
        str: "eine Zeichenkette",
        list: "eine Liste",
        dict: "eine Tabelle",
    }
    return names.get(type(value), type(value).__name__)
