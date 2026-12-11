"""k-bilder: Bilder über die OpenAI-Bild-API erzeugen und bearbeiten."""

from importlib.metadata import PackageNotFoundError, version

try:
    # Die Version steht nur in pyproject.toml; hier wird sie aus den Metadaten
    # des installierten Pakets gelesen.
    __version__ = version("k-bilder")
except PackageNotFoundError:  # Aufruf aus dem Quellbaum ohne Installation
    __version__ = "0+unbekannt"
