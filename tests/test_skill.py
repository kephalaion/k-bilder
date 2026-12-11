"""Der mitgelieferte Skill und k-bilder skill install."""

import pytest

from k_bilder import __version__, cli, skill


def installed(tmp_path):
    return tmp_path / "home" / ".claude" / "skills" / "k-bilder" / "SKILL.md"


def test_skill_has_frontmatter_and_stays_short():
    text = skill.skill_text()
    lines = text.splitlines()
    assert lines[0] == "---"
    end = lines.index("---", 1)
    frontmatter = lines[1:end]
    assert "name: k-bilder" in frontmatter
    description = next(line for line in frontmatter if line.startswith("description: "))
    for trigger in ("Bild erzeugen", "Bild bearbeiten", "Sticker", "Illustration für eine Webseite"):
        assert trigger in description
    assert len(lines) < 150


def test_install_writes_skill_with_version(tmp_path, capsys):
    assert cli.main(["skill", "install"]) == 0
    target = installed(tmp_path)
    text = target.read_text(encoding="utf-8")
    assert text.startswith(skill.skill_text().rstrip("\n"))
    assert text.splitlines()[-1] == f"<!-- k-bilder {__version__} -->"
    assert capsys.readouterr().out == f"Skill installiert: {target} (k-bilder {__version__})\n"
    assert target.stat().st_mode & 0o777 == 0o644
    assert [p.name for p in target.parent.iterdir()] == ["SKILL.md"]


def test_second_install_overwrites(tmp_path):
    assert cli.main(["skill", "install"]) == 0
    target = installed(tmp_path)
    target.write_text("alte Fassung\n", encoding="utf-8")
    assert cli.main(["skill", "install"]) == 0
    text = target.read_text(encoding="utf-8")
    assert "alte Fassung" not in text
    assert text.count(f"<!-- k-bilder {__version__} -->") == 1


def test_install_into_blocked_path_is_one_line(tmp_path, capsys):
    (tmp_path / "home" / ".claude").write_text("eine Datei")
    assert cli.main(["skill", "install"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("k-bilder: Der Skill ließ sich nicht nach")
    assert "ein Teil des Pfads ist kein Verzeichnis" in err
    assert err.count("\n") == 1


def test_install_onto_directory_is_one_line(tmp_path, capsys):
    installed(tmp_path).mkdir(parents=True)
    assert cli.main(["skill", "install"]) == 1
    err = capsys.readouterr().err
    assert "ist ein Verzeichnis" in err
    assert err.count("\n") == 1


def test_missing_skill_in_package(monkeypatch, capsys):
    def missing(name):
        raise FileNotFoundError(name)

    monkeypatch.setattr(skill.resources, "files", missing)
    assert cli.main(["skill", "install"]) == 1
    assert "Der Skill fehlt im installierten Paket" in capsys.readouterr().err


def test_skill_without_action_is_german(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["skill"])
    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert "diese Argumente fehlen: AKTION" in err
    assert "required" not in err


def test_skill_help_is_german(capsys):
    with pytest.raises(SystemExit):
        cli.main(["skill", "--help"])
    out = capsys.readouterr().out
    assert out.startswith("Aufruf: k-bilder skill")
    assert "Aktionen:" in out
    assert "usage" not in out
