"""Ablauf eines Bildbefehls: prüfen, API aufrufen, Bilder schreiben."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from . import api, costs, images
from .config import Config
from .errors import CostLogError, ImageError, InputError, LimitReachedError

QUALITIES = ("low", "medium", "high", "xhigh", "max", "auto")
MAX_VARIANTS = 10
# Ein Sticker wird quadratisch erzeugt und dann verkleinert.
STICKER_REQUEST_SIZE = "1024x1024"

_REPORTED_SIZE = re.compile(r"\d{1,5}x\d{1,5}")


@dataclass(frozen=True)
class Job:
    """Ein Bildbefehl mit allen geprüften Eingaben."""

    command: str
    output: Path
    prompt: str
    model: str
    quality: str
    size: str
    file_format: str
    compression: int | None = None
    count: int = 1
    force: bool = False
    # Das Format, das die API liefern soll; ohne Angabe das der Datei.
    api_format: str | None = None
    # background=transparent und Prüfung, dass das Bild durchsichtige Pixel hat.
    transparent: bool = False
    # Auf STICKER_EDGE verkleinern und als WebP mit Alpha-Kanal speichern.
    sticker: bool = False
    # Nur bei edit: die Referenzbilder und die Maske.
    references: tuple[images.Reference, ...] = ()
    mask: images.Reference | None = None


@dataclass
class Result:
    """Was ein Bildbefehl geschrieben und gekostet hat."""

    files: list[Path]
    model: str
    size: str
    quality: str
    file_format: str
    tokens: costs.Tokens | None
    usd: Decimal
    note: str
    month: str
    month_total: Decimal
    limit: Decimal
    log_failed: bool = False


def resolve_model(
    config: Config, tier: str | None, model: str | None, quality: str | None
) -> tuple[str, str]:
    """Modell und Qualität aus der Stufe; `--model` und `--quality` überschreiben einzeln."""
    name = tier if tier is not None else config.default_tier
    chosen = config.tiers.get(name)
    if chosen is None:
        raise InputError(
            f"Die Stufe {name!r} gibt es nicht; vorhanden: {', '.join(sorted(config.tiers))}."
        )
    model = model.strip() if model is not None else chosen.model
    if not model:
        raise InputError("--model darf nicht leer sein.")
    return model, quality if quality is not None else chosen.quality


def run(job: Job, config: Config, warn: Callable[[str], None]) -> Result:
    """Führt den Befehl aus.

    Reihenfolge: Alles lokal Prüfbare und das Limit vor dem Aufruf der API;
    die Zeile im Kostenlog unmittelbar nach der Antwort, vor jeder weiteren
    Prüfung und vor dem Schreiben der Dateien. Was die API berechnet hat, steht
    so auch dann im Log, wenn k-bilder danach einen Fehler meldet.
    """
    paths = images.output_paths(job.output, job.count)
    images.prepare_outputs(paths, job.force)
    log = costs.CostLog(costs.log_path())
    log.ensure_writable()
    month = costs.month_of(costs.now())
    limit = Decimal(str(config.limit_usd))
    spent = costs.month_summary(log.entries(), month).usd
    if spent >= limit:
        raise LimitReachedError(
            f"Das Kostenlimit ist erreicht: {spent:.4f} von {limit:.2f} USD im Monat "
            f"{month}. Es wird kein Bild erzeugt. Das Limit steht als limit_usd in "
            f"{config.path}."
        )

    client = api.create_client(config)
    api_format = job.api_format or job.file_format
    params: dict[str, Any] = dict(
        model=job.model,
        prompt=job.prompt,
        size=job.size,
        quality=job.quality,
        output_format=api_format,
        output_compression=job.compression if api_format == job.file_format else None,
        background="transparent" if job.transparent else None,
        n=job.count,
    )
    if job.references:
        response = api.edit(
            client,
            images=[ref.upload(f"bild-{i}") for i, ref in enumerate(job.references, 1)],
            mask=job.mask.upload("maske") if job.mask is not None else None,
            **params,
        )
    else:
        response = api.generate(client, **params)

    entry = _log_entry(job, response, paths)
    result = Result(
        files=[],
        model=job.model,
        size=entry.size,
        quality=entry.quality,
        file_format=job.file_format,
        tokens=entry.tokens,
        usd=entry.usd,
        note=entry.note,
        month=entry.month,
        month_total=(spent if entry.month == month else Decimal(0)) + entry.usd,
        limit=limit,
    )
    try:
        log.append(entry)
    except CostLogError as exc:
        result.log_failed = True
        warn(f"{exc} Die Kosten dieses Aufrufs fehlen im Log.")
    if entry.tokens is None:
        warn(
            "Die Antwort der API nennt keine Token-Zahlen (usage); die Kosten dieses "
            "Aufrufs sind unbekannt und mit 0 USD geloggt."
        )

    # Erst alle Bilder prüfen, dann schreiben: Eine Datei am Ausgabepfad heißt,
    # dass der Befehl gelungen ist.
    pictures = [_finish_picture(job, b64) for b64 in api.image_data(response)[: job.count]]
    for path, data in zip(paths, pictures):
        images.write_file(path, data, job.force)
        result.files.append(path)
    return result


def _finish_picture(job: Job, b64: str) -> bytes:
    """Die Bytes für die Datei: geprüft, bei Bedarf umgerechnet oder verkleinert."""
    data = images.decode(b64)
    if not (job.transparent or job.sticker):
        return images.to_format(data, job.file_format, job.compression)
    image = images.open_image(data)
    if job.transparent and not images.has_transparent_pixels(image):
        raise ImageError(
            "Das Bild der Antwort hat keine durchsichtigen Pixel, obwohl ein "
            "durchsichtiger Hintergrund verlangt war; es wurde nicht gespeichert. "
            "Die Kosten stehen im Kostenlog."
        )
    if job.sticker:
        return images.to_sticker(image)
    return images.to_format(data, job.file_format, job.compression)


def _log_entry(job: Job, response: Any, paths: list[Path]) -> costs.Entry:
    tokens = costs.tokens_of(response)
    usd, note = costs.cost(job.model, tokens)
    data = getattr(response, "data", None)
    return costs.Entry(
        timestamp=costs.timestamp_of(costs.now()),
        command=job.command,
        model=job.model,
        size=_reported(getattr(response, "size", None), job.size),
        quality=_reported_quality(getattr(response, "quality", None), job.quality),
        count=len(data) if isinstance(data, list) else 0,
        tokens=tokens,
        usd=usd,
        note=note,
        # Alle Dateien des Aufrufs, bei Varianten mit Zähler.
        output=costs.OUTPUT_SEPARATOR.join(str(path) for path in paths),
        workdir=costs.workdir(),
    )


def _reported(size: Any, requested: str) -> str:
    """Die Größe, die die API meldet; der Wert stammt von fremd und wird geprüft."""
    if isinstance(size, str) and _REPORTED_SIZE.fullmatch(size):
        return size
    return requested


def _reported_quality(quality: Any, requested: str) -> str:
    return quality if isinstance(quality, str) and quality in QUALITIES else requested
