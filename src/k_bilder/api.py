"""Zugang zur OpenAI-API: Client aus Key und base_url, Modellliste, Bildaufrufe, Fehlertexte."""

from __future__ import annotations

import base64
import re
from typing import Any

from .config import Config
from .errors import ApiError, one_line
from .key import check_key, find_key

IMAGE_MODEL_PREFIXES = ("gpt-image", "dall-e")
OPENAI_BASE_URL = "https://api.openai.com/v1"

# Ab so vielen gemeinsamen Zeichen gilt fremder Text als Zitat des Keys. Vier,
# weil Dienste einen Key üblicherweise mit seinen letzten vier Zeichen nennen.
MIN_KEY_PART = 4
_MIN_PART_IN_ID = 8
_MIN_ENCODED_PART = 8
_MAX_FOREIGN_LENGTH = 400
_MAX_ID_LENGTH = 200
# Vorsätze eines Keys, die nicht geheim sind: kurze Wörter aus Kleinbuchstaben
# vor einem Trennzeichen (`sk-`, `sk-proj-`, `sk-svcacct-`). Blieben sie im
# Vergleich, träfe „proj“ jede Meldung, in der „project“ steht.
_LABELS = re.compile(r"^(?:[a-z]{1,8}[-_])+")
# Etwas, das wie ein Key oder ein Authorization-Header aussieht, auch maskiert.
_KEY_SHAPED = re.compile(
    r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_*.•…\-]{6,}|bearer\s+\S|authorization\s*:",
    re.IGNORECASE,
)
_CODE = re.compile(r"[A-Za-z0-9_.-]{1,64}")


def create_client(config: Config, key: str | None = None) -> Any:
    """Erzeugt den OpenAI-Client; ohne `key` läuft die Key-Kette."""
    # Erst hier importiert: `k-bilder --version` und die Hilfe sollen das SDK
    # nicht laden müssen.
    from openai import OpenAI

    if key is None:
        key = find_key(config)
    else:
        # find_key prüft den Key selbst; ein übergebener wird hier geprüft,
        # damit kein Key mit Steuerzeichen den Client erreicht.
        check_key(key, "dem Aufruf")
    # Der Endpunkt von OpenAI wird ausdrücklich übergeben: Bei base_url=None
    # läse das SDK selbst OPENAI_BASE_URL und nähme auch eine leere Variable
    # als Basis-URL. load_config hat die Variable schon mit Vorrang eingerechnet
    # und wertet eine leere als nicht gesetzt.
    try:
        return OpenAI(api_key=key, base_url=config.base_url or OPENAI_BASE_URL)
    except Exception as exc:
        # Der Konstruktor baut den HTTP-Client und kann dabei an der Basis-URL
        # oder an der Umgebung (Proxy-Variablen, Zertifikatsdatei) scheitern,
        # auch mit Fehlern, die nicht aus dem SDK stammen. Die Meldung nennt
        # nur die Fehlerart: Der Text des Fehlers könnte den Key zitieren.
        raise ApiError(
            "Der Client für die API ließ sich nicht erzeugen "
            f"({type(exc).__name__}). Prüfe die Basis-URL und die "
            "Proxy-Einstellungen der Umgebung."
        ) from None


def _client_key(client: Any) -> str | None:
    """Der Key des Clients, um fremden Text in Meldungen darauf zu prüfen."""
    key = getattr(client, "api_key", None)
    return key if isinstance(key, str) else None


def list_models(client: Any) -> list[str]:
    """Alle Modell-ids, die der Key bei der API sieht, sortiert."""
    key = _client_key(client)
    try:
        ids = {model.id for model in client.models.list()}
        if not all(_is_model_id(model_id, key) for model_id in ids):
            raise TypeError("Modell ohne brauchbare id")
        return sorted(ids)
    except Exception as exc:
        # Auch Fehler, die nicht aus dem SDK stammen, enden hier: Antwortet
        # unter der Basis-URL etwas anderes als die API (etwa HTML mit
        # HTTP 200), wirft das SDK AttributeError statt eines OpenAIError.
        raise ApiError(describe_error(exc, key)) from None


def _is_model_id(model_id: Any, key: str | None) -> bool:
    """Eine id, die als Zeile nach stdout darf: druckbar, ohne Leerraum, ohne Key."""
    if not isinstance(model_id, str) or not model_id or len(model_id) > _MAX_ID_LENGTH:
        return False
    if any(not ch.isprintable() or ch.isspace() for ch in model_id):
        return False
    # Ids sind kurz und viele; die Mindestlänge für Fremdtext (4 Zeichen) träfe
    # hier zu oft zufällig. Eine id, die den Key oder ein langes Stück davon
    # trägt, kommt nicht von der erwarteten API.
    return key is None or not quotes_key(model_id, key, min_part=_MIN_PART_IN_ID)


def list_image_models(client: Any) -> list[str]:
    """Die Bildmodelle des Keys: ids, die mit gpt-image oder dall-e beginnen."""
    return [m for m in list_models(client) if m.startswith(IMAGE_MODEL_PREFIXES)]


def generate(
    client: Any,
    *,
    model: str,
    prompt: str,
    size: str,
    quality: str,
    output_format: str,
    output_compression: int | None = None,
    background: str | None = None,
    n: int = 1,
) -> Any:
    """Ruft `images.generate`; gibt die Antwort des SDK zurück."""
    params = _image_params(
        model, prompt, size, quality, output_format, output_compression, background, n
    )
    return _call(client, "generate", params)


def edit(
    client: Any,
    *,
    images: list[tuple[str, bytes, str]],
    mask: tuple[str, bytes, str] | None = None,
    model: str,
    prompt: str,
    size: str,
    quality: str,
    output_format: str,
    output_compression: int | None = None,
    background: str | None = None,
    n: int = 1,
) -> Any:
    """Ruft `images.edit` mit Referenzbildern als (Name, Bytes, MIME-Typ)."""
    params = _image_params(
        model, prompt, size, quality, output_format, output_compression, background, n
    )
    # Ein einzelnes Bild geht als Datei, mehrere als Liste (image[]).
    params["image"] = images[0] if len(images) == 1 else list(images)
    if mask is not None:
        params["mask"] = mask
    return _call(client, "edit", params)


def _image_params(
    model: str,
    prompt: str,
    size: str,
    quality: str,
    output_format: str,
    output_compression: int | None,
    background: str | None,
    n: int,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "size": size,
        "quality": quality,
        "output_format": output_format,
        "n": n,
    }
    if output_compression is not None:
        params["output_compression"] = output_compression
    if background is not None:
        params["background"] = background
    return params


def _call(client: Any, method: str, params: dict[str, Any]) -> Any:
    key = _client_key(client)
    try:
        return getattr(client.images, method)(**params)
    except Exception as exc:
        # Wie bei list_models: Auch Fehler, die nicht aus dem SDK stammen,
        # enden als Meldung ohne Key.
        raise ApiError(describe_error(exc, key)) from None


def image_data(response: Any) -> list[str]:
    """Die Bilder der Antwort als base64-Text, in ihrer Reihenfolge."""
    data = getattr(response, "data", None)
    if not isinstance(data, list) or not data:
        raise ApiError("Die Antwort der API enthält kein Bild.")
    result = []
    for item in data:
        b64 = getattr(item, "b64_json", None)
        if not isinstance(b64, str) or not b64:
            raise ApiError("Die Antwort der API enthält ein Bild ohne Daten (b64_json).")
        result.append(b64)
    return result


def describe_error(exc: BaseException, key: str | None = None) -> str:
    """Macht aus einem Fehler des SDK eine einzeilige deutsche Meldung ohne Key.

    Eigener Text und Fehlerarten können den Key nicht enthalten. Text, der von
    der API oder aus dem SDK stammt, geht nur durch `_foreign_text` in die
    Meldung, also nur, wenn er nachweislich nichts vom Key zitiert. Ohne `key`
    lässt sich das nicht prüfen; dann wird kein fremder Text weitergegeben.
    """
    import openai

    if not isinstance(exc, openai.OpenAIError):
        # Nur die Fehlerart, nicht der Text: Ein fremder Fehler (etwa aus der
        # HTTP-Schicht) könnte den Key in veränderter Form zitieren.
        text = (
            "Unter der Basis-URL antwortet nicht die erwartete API "
            f"({type(exc).__name__}). Prüfe die Basis-URL."
        )
    elif isinstance(exc, openai.AuthenticationError):
        # Die Meldung der API zitiert hier den Key in Teilen; sie wird deshalb
        # nicht weitergegeben.
        text = (
            "Die API hat den API-Key abgelehnt (HTTP 401). "
            "Prüfe, welche Quelle der Key-Kette den Key liefert."
        )
    elif isinstance(exc, openai.PermissionDeniedError):
        text = (
            f"Die API verweigert den Zugriff (HTTP 403{_code(exc, key)}). "
            f"{_foreign_text('Meldung der API', _api_message(exc), key)} "
            "Möglicherweise ist die Organisation für dieses Modell nicht verifiziert."
        )
    elif isinstance(exc, openai.APITimeoutError):
        text = "Die API hat nicht rechtzeitig geantwortet (Zeitüberschreitung)."
    elif isinstance(exc, openai.APIConnectionError):
        # Nur die Fehlerart der Ursache, nicht ihr Text: Die Ursache stammt
        # aus der HTTP-Schicht und kann den Authorization-Header zitieren.
        cause = exc.__cause__
        detail = f" ({type(cause).__name__})" if cause is not None else ""
        text = (
            f"Keine Verbindung zur API{detail}. Prüfe die Basis-URL, das Netz "
            "und die Proxy-Einstellungen der Umgebung."
        )
    elif isinstance(exc, openai.APIStatusError):
        status = exc.status_code if isinstance(exc.status_code, int) else "unbekannt"
        text = (
            f"Die API meldet einen Fehler (HTTP {status}{_code(exc, key)}). "
            f"{_foreign_text('Meldung der API', _api_message(exc), key)}"
        )
    else:
        text = (
            f"Fehler beim Aufruf der API ({type(exc).__name__}). "
            f"{_foreign_text('Meldung des SDK', str(exc), key)}"
        )
    text = one_line(text)
    if key and key in text:
        # Kann nach dem oben Gesagten nicht eintreten; die Zusage soll aber
        # nicht davon abhängen, dass jeder Zweig richtig gebaut ist.
        return f"Fehler beim Aufruf der API ({type(exc).__name__})."
    return text


def quotes_key(text: str, key: str, min_part: int = MIN_KEY_PART) -> bool:
    """Ob `text` den Key zitiert: ganz, in Teilen, maskiert oder umgeschrieben.

    Geprüft wird, nachdem Groß- und Kleinschreibung angeglichen und alles außer
    Buchstaben und Ziffern entfernt ist; eingestreute Trennzeichen, Anführungs-
    zeichen, Maskensterne und Zeilenumbrüche verbergen ein Zitat also nicht.
    Als Zitat gilt:

    - jede Folge von `min_part` Zeichen aus dem geheimen Teil des Keys (der
      Teil hinter Vorsätzen wie `sk-` oder `sk-proj-`, die jeder Key trägt),
    - der Key in Base64- oder Hex-Schreibweise, ab `_MIN_ENCODED_PART` Zeichen,
    - alles, was wie ein Key oder ein Authorization-Header aussieht, auch wenn
      davon nur Maskenzeichen übrig sind (`sk-****`, `Bearer …`).

    Das trifft gelegentlich auch Text, der zufällig vier Zeichen mit dem Key
    teilt. Das ist gewollt: Im Zweifel fehlt die fremde Meldung, nicht die Zusage.
    """
    if _KEY_SHAPED.search(text):
        return True
    squashed = _squash(text)
    secret = _squash(_LABELS.sub("", key))
    if len(secret) < min_part:
        # Kein geheimer Teil in brauchbarer Länge: dann zählt der ganze Key.
        secret = _squash(key) or key.casefold()
        min_part = min(min_part, len(secret))
    if _shares_part(squashed, secret, min_part):
        return True
    raw = key.encode("utf-8", "replace")
    encoded = (
        base64.b64encode(raw).decode("ascii"),
        base64.urlsafe_b64encode(raw).decode("ascii"),
        raw.hex(),
    )
    return any(_shares_part(squashed, _squash(form), _MIN_ENCODED_PART) for form in encoded)


def _squash(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def _shares_part(text: str, secret: str, length: int) -> bool:
    if length < 1 or len(secret) < length:
        return bool(secret) and secret in text
    return any(secret[i:i + length] in text for i in range(len(secret) - length + 1))


def _foreign_text(label: str, text: Any, key: str | None) -> str:
    """Fremder Text als Zitat für die Meldung — oder der Satz, warum er fehlt."""
    if not isinstance(text, str) or not one_line(text):
        return ""
    if not key:
        return f"Die {label} wird nicht gezeigt, weil sie sich nicht auf den API-Key prüfen ließ."
    if quotes_key(text, key):
        return (
            f"Die {label} wird nicht gezeigt, weil sie Zeichenfolgen aus dem "
            "API-Key enthält oder einen Key zitiert."
        )
    text = one_line(text)
    if len(text) > _MAX_FOREIGN_LENGTH:
        text = text[:_MAX_FOREIGN_LENGTH].rstrip() + " …"
    return f"{label}: „{text}“"


def _code(exc: Any, key: str | None) -> str:
    """Der Fehlercode der API als Zusatz `, Code x` — nur wenn er ein Code ist."""
    code = getattr(exc, "code", None)
    if not isinstance(code, str) or not _CODE.fullmatch(code):
        return ""
    if not key or quotes_key(code, key):
        return ""
    return f", Code {code}"


def _api_message(exc: Any) -> str:
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
    return str(getattr(exc, "message", exc))
