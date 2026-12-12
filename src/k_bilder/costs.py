"""Kosten: Preistabelle, Rechnung aus `usage`, Kostenlog mit Dateisperre, Monatssummen."""

from __future__ import annotations

import csv
import io
import os
import re
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Callable, Generator, Iterable, Iterator

from .errors import ConfigError, CostLogError, os_reason

try:
    import fcntl
except ImportError:  # pragma: no cover - nur unter Windows
    # Ohne fcntl gibt es keine Dateisperre; gleichzeitige Sitzungen könnten
    # sich dann beim Schreiben einer Zeile in die Quere kommen.
    fcntl = None  # type: ignore[assignment]


@dataclass(frozen=True)
class Price:
    """Preise in USD je Million Tokens."""

    text_input: Decimal
    image_input: Decimal
    output: Decimal


# Preisseite von OpenAI, Stand PRICES_AS_OF. Alle fünf Bildmodelle kosten
# dasselbe; die niedrigeren Zahlen auf der Seite sind die Batch-Preise.
PRICES_AS_OF = "2026-12-11"
_STANDARD = Price(
    text_input=Decimal("5.00"), image_input=Decimal("8.00"), output=Decimal("30.00")
)
PRICES: dict[str, Price] = {
    "gpt-image-2": _STANDARD,
    "gpt-image-2.5-flare": _STANDARD,
    "gpt-image-2.5-sunburst": _STANDARD,
    "gpt-image-2.6-flare": _STANDARD,
    "gpt-image-2.6-sunburst": _STANDARD,
}
# Damit wird ein Modell gerechnet, das nicht in der Tabelle steht; die Zeile
# im Log trägt dann den Vermerk „geschätzt“.
FALLBACK_PRICE = _STANDARD
# Datierte Fassungen eines Modells (`gpt-image-2-2026-04-21`) kosten wie das Modell.
_SNAPSHOT = re.compile(r"-\d{4}-\d{2}-\d{2}$")

NOTE_ESTIMATED = "geschätzt"
NOTE_UNKNOWN = "unbekannt"
NOTES = ("", NOTE_ESTIMATED, NOTE_UNKNOWN)

HEADER = (
    "zeitstempel",
    "befehl",
    "modell",
    "groesse",
    "qualitaet",
    "anzahl",
    "tokens_text_input",
    "tokens_bild_input",
    "tokens_output",
    "usd",
    "kostenvermerk",
    "ausgabepfad",
    "arbeitsverzeichnis",
)

# Trennt in der Spalte ausgabepfad die Dateien eines Aufrufs mit mehreren Varianten.
OUTPUT_SEPARATOR = "; "

_USD_PLACES = Decimal("0.000001")
_MILLION = Decimal(1_000_000)
_MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\S+")


@dataclass(frozen=True)
class Tokens:
    """Token-Zahlen einer Antwort. `text_input` fehlt, wenn die Antwort den
    Input nicht nach Text und Bild aufteilt; dann zählt er ganz als Bild-Input."""

    text_input: int | None
    image_input: int
    output: int


@dataclass(frozen=True)
class Entry:
    """Eine Zeile des Kostenlogs: ein Aufruf der API."""

    timestamp: str
    command: str
    model: str
    size: str
    quality: str
    count: int
    tokens: Tokens | None
    usd: Decimal
    note: str
    output: str
    workdir: str

    @property
    def month(self) -> str:
        return self.timestamp[:7]


def now() -> datetime:
    """Jetzt in Ortszeit, mit Zeitzone; Tests ersetzen diese Funktion."""
    return datetime.now().astimezone()


def month_of(moment: datetime) -> str:
    return moment.strftime("%Y-%m")


def timestamp_of(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def check_month(text: str) -> str:
    """Prüft eine Monatsangabe JJJJ-MM."""
    if not _MONTH.fullmatch(text):
        raise ValueError(text)
    return text


def tokens_of(response: Any) -> Tokens | None:
    """Die Token-Zahlen aus `usage` der Antwort; None, wenn sie fehlen."""
    usage = _field(response, "usage")
    output = _count(_field(usage, "output_tokens"))
    if output is None:
        return None
    details = _field(usage, "input_tokens_details")
    text = _count(_field(details, "text_tokens"))
    image = _count(_field(details, "image_tokens"))
    if text is not None and image is not None:
        return Tokens(text_input=text, image_input=image, output=output)
    total = _count(_field(usage, "input_tokens"))
    if total is None:
        return None
    return Tokens(text_input=None, image_input=total, output=output)


def _field(obj: Any, name: str) -> Any:
    # Das SDK baut die Antwort ohne Prüfung; hinter einem Proxy kann ein Teil
    # davon ein bloßes dict sein.
    if isinstance(obj, Mapping):
        return obj.get(name)
    return getattr(obj, name, None)


def _count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def price_of(model: str) -> Price | None:
    return PRICES.get(model) or PRICES.get(_SNAPSHOT.sub("", model))


def cost(model: str, tokens: Tokens | None) -> tuple[Decimal, str]:
    """Kosten in USD und Kostenvermerk.

    Ohne Token-Zahlen sind die Kosten unbekannt und zählen 0 USD. Ein Modell
    ohne Preis wird mit FALLBACK_PRICE gerechnet, ein Input ohne Aufteilung
    ganz zum Preis für Bild-Input; beides ist geschätzt. Output-Tokens zählen
    immer zum Preis für Bild-Output, auch Text-Output, falls die Antwort welchen
    nennt; im Zweifel ist die Summe also zu hoch, nicht zu niedrig.
    """
    if tokens is None:
        return Decimal(0), NOTE_UNKNOWN
    price = price_of(model)
    estimated = price is None or tokens.text_input is None
    price = price or FALLBACK_PRICE
    total = (
        (tokens.text_input or 0) * price.text_input
        + tokens.image_input * price.image_input
        + tokens.output * price.output
    ) / _MILLION
    usd = total.quantize(_USD_PLACES, rounding=ROUND_HALF_UP)
    return usd, NOTE_ESTIMATED if estimated else ""


def log_path(env: Mapping[str, str] | None = None) -> Path:
    """Pfad des Kostenlogs; beachtet XDG_STATE_HOME."""
    env = os.environ if env is None else env
    xdg = env.get("XDG_STATE_HOME", "")
    # Wie bei XDG_CONFIG_HOME gilt ein relativer Wert als nicht gesetzt.
    if xdg and Path(xdg).is_absolute():
        base = Path(xdg)
    else:
        try:
            base = Path.home() / ".local" / "state"
        except RuntimeError:
            raise ConfigError(
                "Das Heimatverzeichnis lässt sich nicht bestimmen; "
                "setze HOME oder XDG_STATE_HOME."
            ) from None
    return base / "k-bilder" / "costs.csv"


class CostLog:
    """Das Kostenlog: eine CSV-Datei, an die jede Sitzung unter Sperre anhängt."""

    def __init__(self, path: Path):
        self.path = path

    def ensure_writable(self) -> None:
        """Legt Verzeichnis und Datei an, falls nötig; scheitert vor dem Aufruf der API."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "ab"):
                pass
        except OSError as exc:
            raise CostLogError(
                f"Das Kostenlog {self.path} ist nicht beschreibbar: {_reason(exc)}"
            ) from None

    def append(self, entry: Entry) -> None:
        """Hängt eine Zeile an, mit Kopfzeile, wenn die Datei leer ist."""
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(_row(entry))
        # backslashreplace: Ein Pfad mit Bytes, die kein UTF-8 sind, bleibt
        # lesbar, statt das Schreiben scheitern zu lassen.
        line = buffer.getvalue().encode("utf-8", "backslashreplace")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a+b") as handle, _locked(handle, exclusive=True):
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                if size == 0:
                    header = io.StringIO()
                    csv.writer(header, lineterminator="\n").writerow(HEADER)
                    line = header.getvalue().encode("utf-8") + line
                else:
                    handle.seek(size - 1)
                    if handle.read(1) != b"\n":
                        # Die letzte Zeile ist unvollständig; die neue beginnt
                        # trotzdem auf einer eigenen Zeile.
                        line = b"\n" + line
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            raise CostLogError(
                f"Das Kostenlog {self.path} ließ sich nicht schreiben: {_reason(exc)}"
            ) from None

    def entries(self) -> list[Entry]:
        """Alle Zeilen; ohne Datei keine."""
        try:
            with open(self.path, "rb") as handle, _locked(handle, exclusive=False):
                raw = handle.read()
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise CostLogError(
                f"Das Kostenlog {self.path} ist nicht lesbar: {_reason(exc)}"
            ) from None
        try:
            # utf-8-sig: Ein Tabellenprogramm setzt beim Speichern gern ein BOM davor.
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise CostLogError(f"Das Kostenlog {self.path} ist nicht in UTF-8 kodiert.") from None
        return list(self._parse(text))

    def _parse(self, text: str) -> Iterator[Entry]:
        reader = csv.reader(io.StringIO(text, newline=""))
        first = True
        try:
            for row in reader:
                if first:
                    first = False
                    if tuple(row) != HEADER:
                        raise CostLogError(
                            f"{self.path} ist kein Kostenlog von k-bilder: "
                            "Die erste Zeile ist nicht die erwartete Kopfzeile."
                        )
                    continue
                if not row:
                    continue
                entry = _entry(row)
                if entry is None:
                    raise CostLogError(
                        f"Das Kostenlog {self.path} ist in Zeile {reader.line_num} "
                        "nicht lesbar; bitte die Zeile prüfen."
                    )
                yield entry
        except csv.Error:
            raise CostLogError(
                f"Das Kostenlog {self.path} ist in Zeile {reader.line_num} kein gültiges CSV."
            ) from None


def _reason(exc: OSError) -> str:
    if isinstance(exc, FileExistsError):
        return "ein Teil des Pfads ist eine Datei"
    return os_reason(exc)


@contextmanager
def _locked(handle, exclusive: bool) -> Generator[None, None, None]:
    if fcntl is None:  # pragma: no cover - nur unter Windows
        yield
        return
    fcntl.flock(handle.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
    try:
        yield
    finally:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _row(entry: Entry) -> list[str]:
    tokens = entry.tokens
    return [
        entry.timestamp,
        entry.command,
        entry.model,
        entry.size,
        entry.quality,
        str(entry.count),
        _number(tokens.text_input if tokens else None),
        _number(tokens.image_input if tokens else None),
        _number(tokens.output if tokens else None),
        f"{entry.usd:.6f}",
        entry.note,
        entry.output,
        entry.workdir,
    ]


def _number(value: int | None) -> str:
    return "" if value is None else str(value)


def _entry(row: list[str]) -> Entry | None:
    """Eine Zeile als Entry; None, wenn sie nicht zum Format passt."""
    if len(row) != len(HEADER):
        return None
    values = dict(zip(HEADER, row))
    try:
        if not _TIMESTAMP.fullmatch(values["zeitstempel"]):
            return None
        datetime.fromisoformat(values["zeitstempel"])
        usd = Decimal(values["usd"])
        if not usd.is_finite() or usd < 0:
            return None
        count = int(values["anzahl"])
        text = _optional_int(values["tokens_text_input"])
        image = _optional_int(values["tokens_bild_input"])
        output = _optional_int(values["tokens_output"])
    except (ValueError, ArithmeticError):
        return None
    if values["kostenvermerk"] not in NOTES:
        return None
    tokens = None
    if image is not None and output is not None:
        tokens = Tokens(text_input=text, image_input=image, output=output)
    return Entry(
        timestamp=values["zeitstempel"],
        command=values["befehl"],
        model=values["modell"],
        size=values["groesse"],
        quality=values["qualitaet"],
        count=count,
        tokens=tokens,
        usd=usd,
        note=values["kostenvermerk"],
        output=values["ausgabepfad"],
        workdir=values["arbeitsverzeichnis"],
    )


def _optional_int(text: str) -> int | None:
    if text == "":
        return None
    value = int(text)
    if value < 0:
        raise ValueError(text)
    return value


@dataclass(frozen=True)
class Summary:
    """Summe einer Gruppe von Aufrufen, mit den Aufrufen ohne sichere Kosten."""

    key: str
    usd: Decimal
    calls: int
    unknown: int
    estimated: int


def summarize(entries: Iterable[Entry], key: Callable[[Entry], str]) -> list[Summary]:
    """Summen je Schlüssel, nach Schlüssel sortiert."""
    groups: dict[str, list[Entry]] = {}
    for entry in entries:
        groups.setdefault(key(entry), []).append(entry)
    return [_summary(name, group) for name, group in sorted(groups.items())]


def month_summary(entries: Iterable[Entry], month: str) -> Summary:
    return _summary(month, [e for e in entries if e.month == month])


def _summary(name: str, group: list[Entry]) -> Summary:
    return Summary(
        key=name,
        usd=sum((e.usd for e in group), Decimal(0)),
        calls=len(group),
        unknown=sum(1 for e in group if e.note == NOTE_UNKNOWN),
        estimated=sum(1 for e in group if e.note == NOTE_ESTIMATED),
    )


def workdir() -> str:
    """Das Arbeitsverzeichnis für die Logzeile; leer, wenn es nicht mehr besteht."""
    try:
        return os.getcwd()
    except OSError:
        return ""
