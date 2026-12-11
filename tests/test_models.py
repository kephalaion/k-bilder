import base64
import importlib
from types import SimpleNamespace

import openai
import pytest

try:  # Das SDK baut ab Version 3 auf httpx2, davor auf httpx.
    httpx = importlib.import_module("httpx2")
except ImportError:
    httpx = importlib.import_module("httpx")

from k_bilder import api, cli

SECRET = "sk-test-GEHEIM-123"

ALL_MODELS = [
    "gpt-5",
    "gpt-image-2.6-sunburst",
    "dall-e-3",
    "gpt-image-2",
    "whisper-1",
    "gpt-image-2.6-flare",
]


class FakeModels:
    def __init__(self, ids=None, error=None):
        self.ids = ids or []
        self.error = error
        self.calls = 0

    def list(self):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return [SimpleNamespace(id=model_id) for model_id in self.ids]


def fake_client(ids=None, error=None):
    return SimpleNamespace(api_key=SECRET, models=FakeModels(ids, error))


@pytest.fixture
def use_client(monkeypatch):
    """Ersetzt den OpenAI-Client der CLI durch einen gemockten."""

    def use(client):
        seen = {}

        def create_client(config, key=None):
            seen["config"] = config
            return client

        monkeypatch.setattr(api, "create_client", create_client)
        return seen

    return use


def status_error(cls, status, message):
    request = httpx.Request("GET", "https://api.openai.com/v1/models")
    response = httpx.Response(status, request=request)
    return cls(message, response=response, body={"error": {"message": message}})


def test_list_image_models_filters_and_sorts():
    client = fake_client(ALL_MODELS)
    assert api.list_image_models(client) == [
        "dall-e-3",
        "gpt-image-2",
        "gpt-image-2.6-flare",
        "gpt-image-2.6-sunburst",
    ]
    assert api.list_models(client) == sorted(ALL_MODELS)


def test_models_marks_tier_models(use_client, capsys):
    use_client(fake_client(ALL_MODELS))
    assert cli.main(["models"]) == 0
    out, err = capsys.readouterr()
    assert out.splitlines() == [
        "dall-e-3",
        "gpt-image-2",
        "gpt-image-2.6-flare  [Stufe guenstig]",
        "gpt-image-2.6-sunburst  [Stufe hoch]",
    ]
    assert err == ""


def test_models_all_lists_everything(use_client, capsys):
    use_client(fake_client(ALL_MODELS))
    assert cli.main(["models", "--all"]) == 0
    out, _ = capsys.readouterr()
    assert [line.split()[0] for line in out.splitlines()] == sorted(ALL_MODELS)
    assert "gpt-image-2.6-sunburst  [Stufe hoch]" in out.splitlines()


def test_models_warns_about_missing_tier_model(use_client, capsys):
    use_client(fake_client(["gpt-image-2", "gpt-image-2.6-sunburst"]))
    assert cli.main(["models"]) == 0
    out, err = capsys.readouterr()
    assert out.splitlines() == ["gpt-image-2", "gpt-image-2.6-sunburst  [Stufe hoch]"]
    assert "Warnung" in err
    assert "gpt-image-2.6-flare" in err
    assert "guenstig" in err
    assert "sunburst" not in err


def test_models_passes_base_url_flag(use_client):
    seen = use_client(fake_client(ALL_MODELS))
    assert cli.main(["models", "--base-url", "http://flag.example/v1"]) == 0
    assert seen["config"].base_url == "http://flag.example/v1"


def test_models_without_key_fails_with_one_line(capsys):
    # Kein gemockter Client: Die Key-Kette scheitert, bevor ein Client entsteht.
    assert cli.main(["models"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("k-bilder: Kein API-Key gefunden.")
    assert err.count("\n") == 1
    assert "Traceback" not in err


def test_authentication_error_hides_key(use_client, capsys):
    error = status_error(
        openai.AuthenticationError, 401, f"Incorrect API key provided: {SECRET}."
    )
    use_client(fake_client(error=error))
    assert cli.main(["models"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert "401" in err
    assert SECRET not in err
    assert err.count("\n") == 1
    assert "Traceback" not in err


def test_unverified_organisation(use_client, capsys):
    error = status_error(
        openai.PermissionDeniedError, 403, "Your organization must be verified."
    )
    use_client(fake_client(error=error))
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert "403" in err
    assert "Your organization must be verified." in err
    assert err.count("\n") == 1


def test_network_error(use_client, capsys):
    request = httpx.Request("GET", "https://api.openai.com/v1/models")
    error = openai.APIConnectionError(request=request)
    use_client(fake_client(error=error))
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert "Keine Verbindung zur API" in err
    assert err.count("\n") == 1


@pytest.mark.parametrize(
    "cause_text",
    [
        f"Illegal header value b'Bearer {SECRET}'",
        "Illegal header value " + repr(f"Bearer {SECRET[:8]}\n{SECRET[8:]}".encode()),
        f"abgelehnt: {SECRET[:10]}",
    ],
)
def test_network_error_does_not_quote_cause(use_client, capsys, cause_text):
    # Die HTTP-Schicht zitiert den Authorization-Header in ihrer Meldung, auch
    # maskiert oder in Teilen. Die Meldung nennt deshalb nur die Fehlerart.
    request = httpx.Request("GET", "https://api.openai.com/v1/models")
    error = openai.APIConnectionError(request=request)
    error.__cause__ = httpx.LocalProtocolError(cause_text)
    use_client(fake_client(error=error))
    assert cli.main(["models"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert "Keine Verbindung zur API (LocalProtocolError)" in err
    assert "Illegal" not in err
    assert "GEHEIM" not in err
    assert SECRET[:8] not in err
    assert err.count("\n") == 1


def test_key_with_line_break_never_reaches_client(monkeypatch, capsys):
    import openai as openai_module

    def forbidden(*args, **kwargs):
        raise AssertionError("Client darf nicht erzeugt werden")

    monkeypatch.setattr(openai_module, "OpenAI", forbidden)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fakeSECRET\nzweite-zeile")
    assert cli.main(["models", "--base-url", "http://127.0.0.1:9/v1"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("k-bilder: Der API-Key aus der Umgebungsvariable OPENAI_API_KEY")
    assert "SECRET" not in err
    assert "zweite" not in err
    assert err.count("\n") == 1


def test_create_client_rejects_passed_key_with_control_character():
    from k_bilder.config import load_config
    from k_bilder.errors import KeyNotFoundError

    with pytest.raises(KeyNotFoundError) as excinfo:
        api.create_client(load_config(), key="sk-fake\rSECRET")
    assert "SECRET" not in str(excinfo.value)


def test_other_status_error_redacts_key(use_client, capsys):
    error = status_error(
        openai.InternalServerError, 500, f"kaputt\nmit Key {SECRET} in der Meldung"
    )
    use_client(fake_client(error=error))
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert "HTTP 500" in err
    assert SECRET not in err
    assert err.count("\n") == 1


def test_foreign_error_from_call_is_one_line(use_client, capsys):
    # So scheitert das SDK, wenn unter der Basis-URL HTML mit HTTP 200 kommt.
    error = AttributeError(f"'str' object has no attribute 'x' {SECRET}")
    use_client(fake_client(error=error))
    assert cli.main(["models"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("k-bilder: Unter der Basis-URL antwortet nicht die erwartete API")
    assert "AttributeError" in err
    assert SECRET not in err
    assert err.count("\n") == 1
    assert "Traceback" not in err


def test_models_without_string_ids_is_one_line(use_client, capsys):
    client = fake_client()
    client.models.list = lambda: [SimpleNamespace(id=None), SimpleNamespace(id="a")]
    use_client(client)
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("k-bilder: Unter der Basis-URL")
    assert err.count("\n") == 1


def test_html_answer_with_status_200_is_one_line(monkeypatch, capsys):
    # Lokaler Server statt Mock: Der Fehler entsteht im SDK selbst.
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"<html><body>Proxy</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")
        monkeypatch.setenv("OPENAI_API_KEY", SECRET)
        url = f"http://127.0.0.1:{server.server_address[1]}/v1"
        assert cli.main(["models", "--base-url", url]) == 1
    finally:
        server.shutdown()
        server.server_close()
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("k-bilder: ")
    assert SECRET not in err
    assert err.count("\n") == 1
    assert "Traceback" not in err


def test_base_url_with_carriage_return_reaches_client(monkeypatch):
    from k_bilder.config import load_config

    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    monkeypatch.setenv("OPENAI_BASE_URL", "http://umgebung.example/v1\r")
    client = api.create_client(load_config())
    assert str(client.base_url).rstrip("/") == "http://umgebung.example/v1"


def test_invalid_base_url_is_one_line(monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    assert cli.main(["models", "--base-url", "http://a\rb.example/v1"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("k-bilder: Ungültige Basis-URL aus --base-url")
    assert SECRET not in err
    assert err.count("\n") == 1
    assert "\r" not in err


def test_failing_client_constructor_is_one_line(monkeypatch, capsys):
    import openai as openai_module

    def broken(*args, **kwargs):
        raise ValueError(f"kaputt {SECRET}")

    monkeypatch.setattr(openai_module, "OpenAI", broken)
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("k-bilder: Der Client für die API ließ sich nicht erzeugen")
    assert "ValueError" in err
    assert SECRET not in err
    assert err.count("\n") == 1


def test_create_client_uses_key_chain_and_base_url(monkeypatch):
    from k_bilder.config import load_config

    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    monkeypatch.setenv("OPENAI_BASE_URL", "http://umgebung.example/v1")
    client = api.create_client(load_config())
    assert client.api_key == SECRET
    assert str(client.base_url).rstrip("/") == "http://umgebung.example/v1"


def test_create_client_ignores_empty_base_url_variable(monkeypatch):
    from k_bilder.config import load_config

    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    monkeypatch.setenv("OPENAI_BASE_URL", "")
    client = api.create_client(load_config())
    assert str(client.base_url).rstrip("/") == "https://api.openai.com/v1"


def test_create_client_default_base_url(monkeypatch):
    from k_bilder.config import load_config

    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    client = api.create_client(load_config())
    assert str(client.base_url).rstrip("/") == "https://api.openai.com/v1"


def test_version(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--version"])
    assert excinfo.value.code == 0
    assert capsys.readouterr().out.strip() == "k-bilder 0.1.0"


def test_no_subcommand_shows_help(capsys):
    assert cli.main([]) == 0
    out = capsys.readouterr().out
    assert "Aufruf: k-bilder" in out
    assert "models" in out


def test_timeout_error(use_client, capsys):
    request = httpx.Request("GET", "https://api.openai.com/v1/models")
    use_client(fake_client(error=openai.APITimeoutError(request=request)))
    assert cli.main(["models"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err == "k-bilder: Die API hat nicht rechtzeitig geantwortet (Zeitüberschreitung).\n"


def test_other_sdk_error_names_kind_and_text(use_client, capsys):
    use_client(fake_client(error=openai.OpenAIError("Antwort\nnicht lesbar")))
    assert cli.main(["models"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("k-bilder: Fehler beim Aufruf der API (OpenAIError).")
    assert "Meldung des SDK: „Antwort nicht lesbar“" in err
    assert err.count("\n") == 1
    assert "Traceback" not in err


# Formen, in denen ein Server oder eine Bibliothek den Key zitieren kann.
KEY_QUOTES = [
    SECRET,
    repr(SECRET.encode()),
    repr(f"Bearer {SECRET}"),
    SECRET.lower(),
    SECRET.upper(),
    SECRET[:12],  # nur der Anfang
    "ending in " + SECRET[-5:],  # nur das Ende
    "sk-test-******-123",  # maskiert
    "sk-****************",  # ganz maskiert, aber als Key erkennbar
    " ".join(SECRET),  # gesperrt
    "\\n".join([SECRET[:11], SECRET[11:]]),  # mit eingestreuten Zeichen
    base64.b64encode(SECRET.encode()).decode(),
    SECRET.encode().hex(),
    "Authorization: Bearer abc",
]


def error_of_kind(kind, message):
    if kind == "403":
        return status_error(openai.PermissionDeniedError, 403, message)
    if kind == "500":
        return status_error(openai.InternalServerError, 500, message)
    return openai.OpenAIError(message)


@pytest.mark.parametrize("kind", ["403", "500", "sdk"])
@pytest.mark.parametrize("quote", KEY_QUOTES)
def test_foreign_text_quoting_the_key_is_withheld(use_client, capsys, kind, quote):
    use_client(fake_client(error=error_of_kind(kind, f"Abgelehnt für {quote} heute")))
    assert cli.main(["models"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert "wird nicht gezeigt" in err
    assert "Abgelehnt" not in err
    assert quote not in err
    assert "geheim" not in err.lower()
    assert SECRET[-5:] not in err
    assert err.count("\n") == 1


@pytest.mark.parametrize("kind", ["403", "500", "sdk"])
def test_foreign_text_without_key_is_shown(use_client, capsys, kind):
    message = "Your organization must be verified to use the model `gpt-image-2`."
    use_client(fake_client(error=error_of_kind(kind, message)))
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert f"„{message}“" in err
    assert "wird nicht gezeigt" not in err
    assert err.count("\n") == 1


def test_unverified_organisation_keeps_hint_when_text_is_withheld(use_client, capsys):
    error = status_error(openai.PermissionDeniedError, 403, f"verify {SECRET}")
    use_client(fake_client(error=error))
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert "HTTP 403" in err
    assert "Organisation für dieses Modell nicht verifiziert" in err
    assert "GEHEIM" not in err


def test_foreign_text_is_withheld_when_the_key_is_unknown():
    error = status_error(openai.InternalServerError, 500, "irgendein Text")
    text = api.describe_error(error)
    assert "HTTP 500" in text
    assert "irgendein Text" not in text
    assert "wird nicht gezeigt" in text


def test_long_foreign_text_is_cut(use_client, capsys):
    use_client(fake_client(error=error_of_kind("500", "lang " * 500)))
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert len(err) < 600
    assert err.rstrip().endswith("…“")


def status_error_with_code(code):
    request = httpx.Request("GET", "https://api.openai.com/v1/models")
    response = httpx.Response(429, request=request)
    return openai.RateLimitError(
        "zu viel", response=response, body={"message": "zu viel", "code": code}
    )


def test_error_code_of_the_api_is_shown(use_client, capsys):
    use_client(fake_client(error=status_error_with_code("insufficient_quota")))
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert "(HTTP 429, Code insufficient_quota)" in err
    assert "„zu viel“" in err


@pytest.mark.parametrize("code", [SECRET, "kein code\nzweite Zeile", "x" * 100])
def test_error_code_that_is_no_code_is_dropped(use_client, capsys, code):
    use_client(fake_client(error=status_error_with_code(code)))
    assert cli.main(["models"]) == 1
    err = capsys.readouterr().err
    assert "(HTTP 429)" in err
    assert "GEHEIM" not in err
    assert err.count("\n") == 1


@pytest.mark.parametrize(
    "text, quoted",
    [
        ("Your project has no access to this model.", False),
        ("The task-oriented endpoint is busy, request req_0123456789abcdef.", False),
        ("Missing scopes: model.read", False),
        ("key GEHE is wrong", True),
        ("g-e-h-e-i-m", True),
        ("sk-proj-****", True),
    ],
)
def test_quotes_key(text, quoted):
    assert api.quotes_key(text, SECRET) is quoted


def test_quotes_key_ignores_public_prefix_of_real_looking_key():
    key = "sk-proj-Zq7Lm2Xw9Rt4Vb6Nc8Hd"
    assert not api.quotes_key("Your project must be verified.", key)
    assert api.quotes_key("key ending in c8Hd", key)
    assert api.quotes_key("ZQ7L", key)


def test_quotes_key_with_short_key_without_secret_part():
    assert api.quotes_key("der Wert ab-cd hier", "ab-cd")
    assert not api.quotes_key("etwas anderes", "ab-cd")


@pytest.mark.parametrize(
    "model_id",
    [
        SECRET,
        f"ft:{SECRET.lower()}",
        "gpt-image\n2",
        "gpt image",
        "gpt-image\x1b[31m",
        "",
        "x" * 500,
    ],
)
def test_model_id_that_is_no_id_never_reaches_stdout(use_client, capsys, model_id):
    client = fake_client()
    client.models.list = lambda: [SimpleNamespace(id="gpt-image-2"), SimpleNamespace(id=model_id)]
    use_client(client)
    assert cli.main(["models", "--all"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("k-bilder: Unter der Basis-URL antwortet nicht die erwartete API")
    assert "GEHEIM" not in err.upper()
    assert err.count("\n") == 1
