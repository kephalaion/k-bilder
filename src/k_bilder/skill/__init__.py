"""Der mitgelieferte Skill (SKILL.md in diesem Paket) und `k-bilder skill install`."""

from __future__ import annotations

import os
import tempfile
from importlib import resources
from pathlib import Path

from .. import __version__
from ..errors import KBilderError, os_reason

SKILL_NAME = "k-bilder"


def skill_text() -> str:
    """Der Skill, wie er im Paket liegt."""
    try:
        return (resources.files(__name__) / "SKILL.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise KBilderError(
            "Der Skill fehlt im installierten Paket (k_bilder/skill/SKILL.md); "
            "k-bilder neu installieren."
        ) from None


def target_path() -> Path:
    """Wo der Skill hin gehört: ~/.claude/skills/k-bilder/SKILL.md."""
    try:
        home = Path.home()
    except RuntimeError:
        raise KBilderError(
            "Das Heimatverzeichnis lässt sich nicht bestimmen; setze HOME."
        ) from None
    return home / ".claude" / "skills" / SKILL_NAME / "SKILL.md"


def install() -> Path:
    """Schreibt den Skill mit der Version des Pakets; eine vorhandene Fassung wird ersetzt."""
    content = skill_text().rstrip("\n") + f"\n\n<!-- k-bilder {__version__} -->\n"
    target = target_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        # Erst unter vorläufigem Namen, dann ersetzen: Ein Abbruch lässt keinen
        # halben Skill zurück, den der Assistent dann läse.
        fd, temp = tempfile.mkstemp(prefix=".SKILL.", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
            # mkstemp legt mit 0600 an; der Skill soll wie eine gewöhnlich
            # angelegte Datei lesbar sein.
            os.chmod(temp, 0o644)
            os.replace(temp, target)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
    except FileExistsError:
        raise KBilderError(
            f"Der Skill ließ sich nicht nach {target} schreiben: "
            "Ein Teil des Pfads ist eine Datei."
        ) from None
    except OSError as exc:
        raise KBilderError(
            f"Der Skill ließ sich nicht nach {target} schreiben: {os_reason(exc)}"
        ) from None
    return target
