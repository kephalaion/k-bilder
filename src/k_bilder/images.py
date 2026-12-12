"""Bilder und Pfade: Größen prüfen, Ausgabepfade bilden, Bilder der Antwort schreiben."""

from __future__ import annotations

import base64
import binascii
import io
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .errors import ImageError, InputError, os_reason

FORMATS = ("webp", "png", "jpeg")
EXTENSIONS = {".webp": "webp", ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg"}
DEFAULT_FORMAT = "webp"
DEFAULT_COMPRESSION = 80
# Nur diese Formate kennen output_compression.
COMPRESSIBLE = ("webp", "jpeg")
# Nur diese Formate tragen einen Alpha-Kanal.
TRANSPARENT_FORMATS = ("webp", "png")

# Regeln der API für freie Größen (Leitfaden von OpenAI, Stand 2026-12-11).
SIZE_SHORTCUTS = {"2K": (2048, 2048), "4K": (3840, 2160)}
SIZE_MULTIPLE = 16
MAX_EDGE = 3840
MAX_RATIO = 3
MIN_PIXELS = 655_360
MAX_PIXELS = 8_294_400

_SIZE = re.compile(r"(\d{1,6})[xX](\d{1,6})")
_PILLOW_FORMATS = {"webp": "WEBP", "png": "PNG", "jpeg": "JPEG"}


def parse_size(text: str) -> str:
    """Löst Kürzel auf und prüft die Regeln; Ergebnis `auto` oder `BREITExHÖHE`."""
    value = text.strip()
    if value.lower() == "auto":
        return "auto"
    shortcut = SIZE_SHORTCUTS.get(value.upper())
    if shortcut is not None:
        return f"{shortcut[0]}x{shortcut[1]}"
    match = _SIZE.fullmatch(value)
    if match is None:
        raise InputError(
            f"Ungültige Größe {value!r}: erwartet auto, 2K, 4K oder BREITExHÖHE, etwa 1536x1024."
        )
    width, height = int(match.group(1)), int(match.group(2))
    rule = _size_violation(width, height)
    if rule is not None:
        raise InputError(f"Ungültige Größe {width}x{height}: {rule}.")
    return f"{width}x{height}"


def fitting_size(size: tuple[int, int]) -> str | None:
    """`BREITExHÖHE`, wenn die API diese Größe annimmt, sonst None."""
    width, height = size
    if _size_violation(width, height) is not None:
        return None
    return f"{width}x{height}"


def _size_violation(width: int, height: int) -> str | None:
    if width == 0 or height == 0:
        return "beide Kanten müssen länger als 0 px sein"
    if width % SIZE_MULTIPLE or height % SIZE_MULTIPLE:
        return f"beide Kanten müssen Vielfache von {SIZE_MULTIPLE} sein"
    if max(width, height) > MAX_EDGE:
        return f"keine Kante darf länger als {MAX_EDGE} px sein"
    if max(width, height) > MAX_RATIO * min(width, height):
        return f"das Seitenverhältnis darf höchstens {MAX_RATIO}:1 sein"
    pixels = width * height
    if not MIN_PIXELS <= pixels <= MAX_PIXELS:
        return (
            f"das Bild muss {MIN_PIXELS:,} bis {MAX_PIXELS:,} Pixel haben, "
            f"hat aber {pixels:,}"
        ).replace(",", ".")
    return None


def resolve_format(output: Path, requested: str | None) -> str:
    """Format der Datei: `--format`, sonst die Endung von `-o`, sonst WebP.

    Eine bekannte Endung muss zum Format passen; eine Datei `bild.png` mit
    WebP-Inhalt führte jedes Programm in die Irre. Ohne Endung gilt das Format,
    eine andere Endung wird abgelehnt.
    """
    suffix = output.suffix.lower()
    from_suffix = EXTENSIONS.get(suffix)
    if suffix and from_suffix is None:
        raise InputError(
            f"Unbekannte Endung {output.suffix!r} in {output}: erlaubt sind "
            ".webp, .png, .jpg, .jpeg oder keine Endung."
        )
    if requested is None:
        return from_suffix or DEFAULT_FORMAT
    if from_suffix is not None and from_suffix != requested:
        raise InputError(
            f"Die Endung {output.suffix!r} von {output} passt nicht zum Format {requested}."
        )
    return requested


def output_paths(output: Path, count: int) -> list[Path]:
    """Die Pfade der Bilder; bei mehr als einem ein Zähler vor der Endung."""
    if count == 1:
        return [output]
    return [output.with_name(f"{output.stem}-{i}{output.suffix}") for i in range(1, count + 1)]


def prepare_outputs(paths: list[Path], force: bool) -> None:
    """Prüft die Ausgabepfade vor dem Aufruf der API und legt fehlende Verzeichnisse an."""
    for path in paths:
        if path.is_dir():
            raise InputError(f"Der Ausgabepfad {path} ist ein Verzeichnis.")
        if not force and (path.exists() or path.is_symlink()):
            raise InputError(
                f"Die Datei {path} ist schon vorhanden; mit --force wird sie überschrieben."
            )
    parent = paths[0].parent
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except FileExistsError:
        raise InputError(
            f"Das Verzeichnis {parent} lässt sich nicht anlegen: Ein Teil des Pfads ist eine Datei."
        ) from None
    except OSError as exc:
        raise InputError(
            f"Das Verzeichnis {parent} lässt sich nicht anlegen: {os_reason(exc)}"
        ) from None
    if not os.access(parent, os.W_OK | os.X_OK):
        raise InputError(f"In das Verzeichnis {parent} lässt sich nicht schreiben.")


def decode(b64: str) -> bytes:
    """Dekodiert das Bild der Antwort aus base64."""
    try:
        return base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ImageError("Die Antwort der API enthält kein gültiges base64-Bild.") from None


def open_image(data: bytes):
    """Öffnet ein Bild der Antwort mit Pillow und lädt es ganz."""
    image, error = _load(data)
    if image is None:
        raise ImageError(f"Das Bild der Antwort ist kein lesbares Bild ({error}).")
    return image


def _load(data: bytes):
    """(Bild, None) oder (None, Fehlerart); Pillow meldet Unlesbares auf viele Arten."""
    from PIL import Image

    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        return None, type(exc).__name__
    return image, None


def has_alpha(image) -> bool:
    """Ob das Bild einen Alpha-Kanal oder eine Transparenzfarbe hat."""
    return image.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in image.info


def has_transparent_pixels(image) -> bool:
    """Ob das Bild mindestens ein ganz durchsichtiges Pixel hat (Alpha 0).

    Ein Alpha-Kanal allein reicht nicht: Ein Modell kann RGBA liefern und den
    Hintergrund trotzdem deckend malen.
    """
    if not has_alpha(image):
        return False
    lowest, _ = image.convert("RGBA").getchannel("A").getextrema()
    return lowest == 0


# Telegram verlangt für statische Sticker eine Kante von genau 512 px.
STICKER_EDGE = 512
STICKER_QUALITY = 80


def to_sticker(image) -> bytes:
    """Verkleinert auf STICKER_EDGE x STICKER_EDGE und speichert als WebP mit Alpha-Kanal.

    Ein Bild, das nicht quadratisch ist, wird eingepasst und auf durchsichtigem
    Grund zentriert, statt verzerrt zu werden.
    """
    from PIL import Image

    image = image.convert("RGBA")
    scale = STICKER_EDGE / max(image.width, image.height)
    width = max(1, round(image.width * scale))
    height = max(1, round(image.height * scale))
    image = image.resize((width, height), Image.Resampling.LANCZOS)
    if (width, height) != (STICKER_EDGE, STICKER_EDGE):
        canvas = Image.new("RGBA", (STICKER_EDGE, STICKER_EDGE), (0, 0, 0, 0))
        canvas.paste(
            image, ((STICKER_EDGE - image.width) // 2, (STICKER_EDGE - image.height) // 2)
        )
        image = canvas
    buffer = io.BytesIO()
    image.save(buffer, "WEBP", quality=STICKER_QUALITY)
    return buffer.getvalue()


@dataclass(frozen=True)
class Reference:
    """Ein Referenzbild oder eine Maske für `edit`, vor dem Aufruf gelesen und geprüft."""

    path: Path
    data: bytes
    image_format: str
    size: tuple[int, int]
    alpha: bool

    def upload(self, name: str) -> tuple[str, bytes, str]:
        """Die Datei für das SDK: (Name, Bytes, MIME-Typ).

        Der Name ist neutral (`bild-1.png`), nicht der lokale Dateiname: Der
        bliebe sonst bei der API, und ein Name mit Bytes, die kein UTF-8 sind,
        ließe die Anfrage scheitern.
        """
        extension = "jpg" if self.image_format == "JPEG" else self.image_format.lower()
        return f"{name}.{extension}", self.data, _MIME[self.image_format]


_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
MAX_REFERENCES = 16
MAX_REFERENCE_BYTES = 50 * 1024 * 1024


def read_reference(text: str, what: str) -> Reference:
    """Liest ein Referenzbild oder eine Maske; `what` nennt es in Meldungen."""
    path = Path(text)
    if path.is_dir():
        raise InputError(f"{what} {path} ist ein Verzeichnis.")
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_REFERENCE_BYTES + 1)
    except OSError as exc:
        raise InputError(f"{what} {path} ist nicht lesbar: {os_reason(exc)}") from None
    if len(data) > MAX_REFERENCE_BYTES:
        raise InputError(f"{what} {path} ist größer als 50 MB.")
    image, error = _load(data)
    if image is None:
        raise InputError(f"{what} {path} ist kein lesbares Bild ({error}).")
    if image.format not in _MIME:
        raise InputError(
            f"{what} {path} ist kein PNG-, JPEG- oder WebP-Bild "
            f"({image.format or 'unbekanntes Format'})."
        )
    return Reference(
        path=path,
        data=data,
        image_format=image.format,
        size=image.size,
        alpha=has_alpha(image),
    )


def check_mask(mask: Reference, first: Reference) -> None:
    """Die Maske muss so groß sein wie das erste Bild und einen Alpha-Kanal haben."""
    if mask.size != first.size:
        raise InputError(
            f"Die Maske {mask.path} ist {mask.size[0]}x{mask.size[1]} px groß, das erste "
            f"Bild {first.path} aber {first.size[0]}x{first.size[1]} px; beide müssen "
            "gleich groß sein."
        )
    if not mask.alpha:
        raise InputError(
            f"Die Maske {mask.path} hat keinen Alpha-Kanal; die API bearbeitet die "
            "durchsichtigen Stellen der Maske."
        )


def to_format(data: bytes, fmt: str, compression: int | None) -> bytes:
    """Die Bilddaten im Format `fmt`; umgerechnet nur, wenn die API ein anderes lieferte.

    Die API liefert das verlangte Format direkt. Ein Proxy kann `output_format`
    aber übergehen; dann rechnet Pillow um, statt PNG-Daten unter `.webp`
    abzulegen. `compression` gilt dabei wie bei der API als Qualität
    (100 = beste); ungeprüft, ob die API die Zahl genauso deutet.
    """
    image = open_image(data)
    if image.format == _PILLOW_FORMATS[fmt]:
        return data
    return encode(image, fmt, compression)


def encode(image, fmt: str, compression: int | None) -> bytes:
    """Speichert ein Pillow-Bild als `fmt` in Bytes."""
    options = {}
    if fmt in COMPRESSIBLE:
        options["quality"] = DEFAULT_COMPRESSION if compression is None else compression
    if fmt == "jpeg" and image.mode not in ("RGB", "L"):
        # JPEG kennt keinen Alpha-Kanal.
        image = image.convert("RGB")
    elif fmt != "jpeg" and image.mode not in ("RGB", "RGBA", "L", "LA"):
        image = image.convert("RGBA")
    buffer = io.BytesIO()
    image.save(buffer, _PILLOW_FORMATS[fmt], **options)
    return buffer.getvalue()


def write_file(path: Path, data: bytes, force: bool) -> None:
    """Schreibt eine Bilddatei.

    Ohne `force` wird exklusiv angelegt: Hat eine andere Sitzung die Datei seit
    der Prüfung vor dem Aufruf angelegt, wird sie nicht überschrieben. Mit
    `force` entsteht die Datei unter einem vorläufigen Namen und ersetzt dann
    die alte; ein Abbruch lässt so keine halbe Datei zurück.
    """
    try:
        if force:
            _replace(path, data)
        else:
            with open(path, "xb") as handle:
                try:
                    handle.write(data)
                except BaseException:
                    handle.close()
                    path.unlink(missing_ok=True)
                    raise
    except FileExistsError:
        raise ImageError(
            f"Die Datei {path} ist inzwischen vorhanden und wurde nicht überschrieben."
        ) from None
    except OSError as exc:
        raise ImageError(f"Die Datei {path} ließ sich nicht schreiben: {os_reason(exc)}") from None


def _replace(path: Path, data: bytes) -> None:
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        # mkstemp legt mit 0600 an; die Datei soll die Rechte bekommen, die
        # ein gewöhnliches Anlegen unter der umask des Nutzers ergäbe.
        os.chmod(temp, 0o666 & ~_umask())
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _umask() -> int:
    mask = os.umask(0o022)
    os.umask(mask)
    return mask
