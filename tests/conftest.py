import io
from types import SimpleNamespace
from unittest.mock import create_autospec

import pytest
from openai.resources.images import Images
from openai.types import ImagesResponse

SECRET = "sk-test-GEHEIM-123"

# So sah `usage` in der Antwort der echten API aus (2026-12-11, gpt-image-2.6-sunburst,
# quality=low, 1024x1024).
REAL_USAGE = {
    "input_tokens": 21,
    "input_tokens_details": {"image_tokens": 0, "text_tokens": 21},
    "output_tokens": 824,
    "total_tokens": 845,
    "output_tokens_details": {"image_tokens": 824, "text_tokens": 0},
}


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    """Kein Test sieht den echten Key, die echte Konfiguration, das echte Kostenlog,
    das echte Home oder eine echte .env."""
    for name in (
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "OPENAI_ORG_ID",
        "OPENAI_PROJECT_ID",
        "K_BILDER_RELEASE_URL",
        "K_BILDER_VERSION",
    ):
        monkeypatch.delenv(name, raising=False)
    config_home = tmp_path / "config"
    state_home = tmp_path / "state"
    home = tmp_path / "home"
    workdir = tmp_path / "work"
    for directory in (config_home, state_home, home, workdir):
        directory.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    monkeypatch.setenv("XDG_STATE_HOME", str(state_home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(workdir)
    return tmp_path


@pytest.fixture
def write_config(tmp_path):
    """Schreibt die Konfigurationsdatei des Tests und gibt ihren Pfad zurück."""

    def write(text: str):
        path = tmp_path / "config" / "k-bilder" / "config.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    return write


def make_image(fmt="WEBP", size=(32, 32), transparent=False, mode=None):
    """Ein kleines echtes Bild als Bytes; mit `transparent` ist die linke Hälfte durchsichtig."""
    from PIL import Image

    mode = mode or ("RGBA" if transparent or fmt in ("PNG", "WEBP") else "RGB")
    image = Image.new(mode, size, (200, 30, 30, 255)[: len(mode)] if mode != "L" else 128)
    if transparent:
        image.paste((0, 0, 0, 0), (0, 0, size[0] // 2, size[1]))
    buffer = io.BytesIO()
    options = {"lossless": True} if fmt == "WEBP" else {}
    image.save(buffer, fmt, **options)
    return buffer.getvalue()


def make_response(pictures, usage=REAL_USAGE, **fields):
    """Eine Antwort des SDK mit den Bildern als base64 und `usage`."""
    import base64

    data = {
        "created": 1765450000,
        "data": [{"b64_json": base64.b64encode(p).decode("ascii")} for p in pictures],
        **fields,
    }
    if usage is not None:
        data["usage"] = usage
    return ImagesResponse.model_validate(data)


@pytest.fixture
def image_client(monkeypatch):
    """Ersetzt den Client der CLI durch einen gemockten.

    `images` ist an die Signatur des SDK gebunden (create_autospec): Ein
    Parameter, den das SDK nicht kennt, lässt den Aufruf scheitern.
    """
    from k_bilder import api

    def use(response=None, error=None):
        images = create_autospec(Images, instance=True)
        for method in (images.generate, images.edit):
            if error is not None:
                method.side_effect = error
            else:
                method.return_value = response
        client = SimpleNamespace(api_key=SECRET, images=images)
        monkeypatch.setattr(api, "create_client", lambda config, key=None: client)
        return client

    return use
