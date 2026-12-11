import pytest


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    """Kein Test sieht den echten Key, die echte Konfiguration oder eine echte .env."""
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID"):
        monkeypatch.delenv(name, raising=False)
    config_home = tmp_path / "config"
    workdir = tmp_path / "work"
    config_home.mkdir()
    workdir.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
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
