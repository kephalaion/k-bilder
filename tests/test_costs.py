"""Preise, Kostenlog, Monatslimit und k-bilder costs."""

import csv
import importlib
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import openai
import pytest

from k_bilder import cli, costs, images
from k_bilder.errors import CostLogError, ImageError

from conftest import SECRET, make_image, make_response

try:  # Das SDK baut ab Version 3 auf httpx2, davor auf httpx.
    httpx = importlib.import_module("httpx2")
except ImportError:
    httpx = importlib.import_module("httpx")

CET = timezone(timedelta(hours=1))
DECEMBER = datetime(2026, 12, 11, 17, 50, 6, tzinfo=CET)


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    """Die Uhr steht auf dem 11.12.2026; Tests stellen sie mit set_now um."""
    moment = {"now": DECEMBER}
    monkeypatch.setattr(costs, "now", lambda: moment["now"])

    def set_now(value):
        moment["now"] = value

    return set_now


@pytest.fixture
def log(tmp_path):
    return costs.CostLog(tmp_path / "state" / "k-bilder" / "costs.csv")


def entry(usd="0.024825", month="2026-12", model="gpt-image-2.6-sunburst", note="", tokens=True):
    return costs.Entry(
        timestamp=f"{month}-05T10:00:00+01:00",
        command="gen",
        model=model,
        size="1024x1024",
        quality="high",
        count=1,
        tokens=costs.Tokens(21, 0, 824) if tokens else None,
        usd=Decimal(usd),
        note=note,
        output="/tmp/bild.webp",
        workdir="/tmp",
    )


def log_rows(log):
    with open(log.path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


# --- Rechnung ---------------------------------------------------------------


def test_cost_of_the_real_answer():
    response = make_response([make_image()])
    tokens = costs.tokens_of(response)
    assert tokens == costs.Tokens(text_input=21, image_input=0, output=824)
    # 21 * 5 / 1e6 + 824 * 30 / 1e6
    assert costs.cost("gpt-image-2.6-sunburst", tokens) == (Decimal("0.024825"), "")


def test_image_input_has_its_own_price():
    tokens = costs.Tokens(text_input=100, image_input=1000, output=2000)
    usd, note = costs.cost("gpt-image-2.6-flare", tokens)
    assert usd == Decimal("0.0685")  # 0.0005 + 0.008 + 0.06
    assert note == ""


@pytest.mark.parametrize(
    "model",
    [
        "gpt-image-2",
        "gpt-image-2-2026-04-21",
        "gpt-image-2.5-flare",
        "gpt-image-2.5-sunburst-2026-08-01",
        "gpt-image-2.6-flare",
        "gpt-image-2.6-sunburst",
    ],
)
def test_known_models_and_snapshots_are_not_estimated(model):
    assert costs.cost(model, costs.Tokens(21, 0, 824))[1] == ""


def test_unknown_model_is_estimated_with_the_standard_prices():
    usd, note = costs.cost("gpt-image-9", costs.Tokens(21, 0, 824))
    assert usd == Decimal("0.024825")
    assert note == "geschätzt"


def test_input_without_split_counts_as_image_input_and_is_estimated():
    usage = {"input_tokens": 1000, "output_tokens": 0, "total_tokens": 1000}
    tokens = costs.tokens_of({"usage": usage})
    assert tokens == costs.Tokens(text_input=None, image_input=1000, output=0)
    assert costs.cost("gpt-image-2", tokens) == (Decimal("0.008000"), "geschätzt")


@pytest.mark.parametrize(
    "usage",
    [
        None,
        {},
        {"output_tokens": "824"},
        {"output_tokens": -1, "input_tokens": 1},
        {"output_tokens": True, "input_tokens": 1},
        {"output_tokens": 824},
    ],
)
def test_missing_or_broken_usage_is_unknown(usage):
    tokens = costs.tokens_of({"usage": usage})
    assert tokens is None
    assert costs.cost("gpt-image-2", tokens) == (Decimal(0), "unbekannt")


def test_log_path_follows_xdg_state_home(tmp_path, monkeypatch):
    assert costs.log_path() == tmp_path / "state" / "k-bilder" / "costs.csv"
    monkeypatch.setenv("XDG_STATE_HOME", "relativ")
    assert costs.log_path() == tmp_path / "home" / ".local" / "state" / "k-bilder" / "costs.csv"
    monkeypatch.delenv("XDG_STATE_HOME")
    assert costs.log_path() == tmp_path / "home" / ".local" / "state" / "k-bilder" / "costs.csv"


# --- Kostenlog --------------------------------------------------------------


def test_missing_log_has_no_entries(log):
    assert log.entries() == []


def test_append_writes_header_once_and_reads_back(log):
    log.append(entry())
    log.append(entry(usd="1.5", note="geschätzt"))
    lines = log.path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(costs.HEADER)
    assert len(lines) == 3
    read = log.entries()
    assert read[0] == entry()
    assert read[1].usd == Decimal("1.5")
    assert read[1].note == "geschätzt"


def test_entry_without_tokens_has_empty_fields(log):
    log.append(entry(usd="0", note="unbekannt", tokens=False))
    row = log_rows(log)[0]
    assert (row["tokens_text_input"], row["tokens_bild_input"], row["tokens_output"]) == ("", "", "")
    assert row["usd"] == "0.000000"
    assert row["kostenvermerk"] == "unbekannt"
    assert log.entries()[0].tokens is None


def test_append_after_incomplete_last_line(log):
    log.append(entry())
    with open(log.path, "ab") as handle:
        handle.write(b"2026-12-05T10:00:00+01:00,gen")  # abgebrochene Zeile
    log.append(entry())
    lines = log.path.read_text(encoding="utf-8").splitlines()
    assert lines[-1].startswith("2026-12-05T10:00:00+01:00,gen,gpt-image")
    with pytest.raises(CostLogError) as excinfo:
        log.entries()
    assert "in Zeile 3 nicht lesbar" in str(excinfo.value)


def test_concurrent_appends_stay_whole_lines(log):
    def write_many():
        own = costs.CostLog(log.path)
        for _ in range(15):
            own.append(entry())

    threads = [threading.Thread(target=write_many) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(log.entries()) == 60
    assert log.path.read_text(encoding="utf-8").count(",".join(costs.HEADER)) == 1


@pytest.mark.parametrize(
    "content, message",
    [
        ("datum,betrag\n", "kein Kostenlog von k-bilder"),
        (",".join(costs.HEADER) + "\nkaputt\n", "in Zeile 2 nicht lesbar"),
        (",".join(costs.HEADER) + "\n" + "x," * 12 + "x\n", "in Zeile 2 nicht lesbar"),
    ],
)
def test_broken_log_is_reported_with_the_line(log, content, message):
    log.path.parent.mkdir(parents=True)
    log.path.write_text(content, encoding="utf-8")
    with pytest.raises(CostLogError) as excinfo:
        log.entries()
    assert message in str(excinfo.value)


def test_log_with_bom_and_empty_lines_is_read(log):
    log.append(entry())
    log.path.write_bytes(b"\xef\xbb\xbf" + log.path.read_bytes() + b"\n\n")
    assert len(log.entries()) == 1


def test_log_that_is_not_utf8(log):
    log.path.parent.mkdir(parents=True)
    log.path.write_bytes(b"\xff\xfe kaputt")
    with pytest.raises(CostLogError) as excinfo:
        log.entries()
    assert "nicht in UTF-8 kodiert" in str(excinfo.value)


def test_path_with_undecodable_bytes_is_logged_readably(log):
    log.append(costs.Entry(**{**entry().__dict__, "output": "/tmp/kaputt\udcff.webp"}))
    assert log.entries()[0].output == "/tmp/kaputt\\udcff.webp"


def test_summaries_per_month_and_model():
    entries = [
        entry(month="2026-11", usd="1"),
        entry(month="2026-12", usd="2", model="gpt-image-2.6-flare"),
        entry(month="2026-12", usd="0", note="unbekannt", tokens=False),
        entry(month="2026-12", usd="3", note="geschätzt"),
    ]
    by_month = costs.summarize(entries, lambda e: e.month)
    assert [(s.key, s.usd, s.calls, s.unknown, s.estimated) for s in by_month] == [
        ("2026-11", Decimal(1), 1, 0, 0),
        ("2026-12", Decimal(5), 3, 1, 1),
    ]
    by_model = costs.summarize(entries, lambda e: e.model)
    assert [(s.key, s.usd) for s in by_model] == [
        ("gpt-image-2.6-flare", Decimal(2)),
        ("gpt-image-2.6-sunburst", Decimal(4)),
    ]


# --- gen mit Kostenlog und Limit --------------------------------------------


def test_gen_logs_the_call_and_reports_costs(image_client, capsys, log, tmp_path):
    image_client(make_response([make_image()], size="1024x1024", quality="high"))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 0
    rows = log_rows(log)
    assert len(rows) == 1
    row = rows[0]
    assert row["zeitstempel"] == "2026-12-11T17:50:06+01:00"
    assert row["befehl"] == "gen"
    assert row["modell"] == "gpt-image-2.6-sunburst"
    assert row["groesse"] == "1024x1024"
    assert row["qualitaet"] == "high"
    assert row["anzahl"] == "1"
    assert (row["tokens_text_input"], row["tokens_bild_input"], row["tokens_output"]) == ("21", "0", "824")
    assert row["usd"] == "0.024825"
    assert row["kostenvermerk"] == ""
    assert row["ausgabepfad"] == str(tmp_path / "work" / "bild.webp")
    assert row["arbeitsverzeichnis"] == str(tmp_path / "work")
    out = capsys.readouterr().out.splitlines()
    assert "Tokens Text-Input 21, Bild-Input 0, Output 824" in out[1]
    assert "Kosten 0.0248 USD" in out[1]
    assert "Monat 2026-12: 0.0248 von 108.00 USD" in out[1]
    assert SECRET not in log.path.read_text(encoding="utf-8")


def test_gen_json_carries_tokens_and_month_total(image_client, capsys, log):
    log.append(entry(usd="1.000000"))
    image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["tokens"] == {"text_input": 21, "bild_input": 0, "output": 824}
    assert result["kosten_usd"] == pytest.approx(0.024825)
    assert result["kostenvermerk"] == ""
    assert result["monat"] == "2026-12"
    assert result["monatssumme_usd"] == pytest.approx(1.024825)
    assert result["limit_usd"] == 108.0
    assert result["kostenlog_geschrieben"] is True


def test_limit_reached_stops_before_the_call(image_client, capsys, log, write_config, tmp_path):
    write_config("limit_usd = 2\n")
    log.append(entry(usd="1.5"))
    log.append(entry(usd="0.5"))
    client = image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 3
    out, err = capsys.readouterr()
    assert out == ""
    assert "Das Kostenlimit ist erreicht: 2.0000 von 2.00 USD im Monat 2026-12" in err
    assert "limit_usd" in err
    assert err.count("\n") == 1
    client.images.generate.assert_not_called()
    assert len(log.entries()) == 2
    assert not (tmp_path / "work" / "bild.webp").exists()


def test_limit_zero_allows_nothing(image_client, write_config):
    write_config("limit_usd = 0\n")
    client = image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 3
    client.images.generate.assert_not_called()


def test_limit_counts_only_the_current_month(image_client, log, write_config, fixed_now):
    write_config("limit_usd = 2\n")
    log.append(entry(month="2026-11", usd="5"))
    client = image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 0
    client.images.generate.assert_called_once()
    # Am ersten Januar zählt der Dezember nicht mehr.
    log.append(entry(month="2026-12", usd="5"))
    fixed_now(datetime(2027, 1, 1, 0, 0, 1, tzinfo=CET))
    assert cli.main(["gen", "-o", "bild2.webp", "--prompt", "x"]) == 0
    assert log.entries()[-1].timestamp == "2027-01-01T00:00:01+01:00"


def test_answer_without_usage_is_logged_as_unknown(image_client, capsys, log, tmp_path):
    image_client(make_response([make_image()], usage=None))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 0
    row = log_rows(log)[0]
    assert (row["tokens_text_input"], row["tokens_bild_input"], row["tokens_output"]) == ("", "", "")
    assert row["usd"] == "0.000000"
    assert row["kostenvermerk"] == "unbekannt"
    out, err = capsys.readouterr()
    assert err.startswith("k-bilder: Warnung: Die Antwort der API nennt keine Token-Zahlen")
    assert err.count("\n") == 1
    assert "Tokens unbekannt, Kosten unbekannt (mit 0 USD geloggt)" in out
    assert (tmp_path / "work" / "bild.webp").exists()


def test_unknown_model_is_logged_as_estimated(image_client, capsys, log):
    image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x", "--model", "gpt-image-9"]) == 0
    assert log_rows(log)[0]["kostenvermerk"] == "geschätzt"
    assert "Kosten 0.0248 USD (geschätzt)" in capsys.readouterr().out


def test_log_line_is_written_even_if_writing_the_file_fails(image_client, capsys, log, monkeypatch):
    def broken(path, data, force):
        raise ImageError(f"Die Datei {path} ließ sich nicht schreiben: kein Platz mehr auf dem Datenträger")

    monkeypatch.setattr(images, "write_file", broken)
    image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 1
    err = capsys.readouterr().err
    assert "kein Platz mehr" in err
    assert len(log.entries()) == 1
    assert log.entries()[0].usd == Decimal("0.024825")


def test_log_line_is_written_even_if_the_image_is_unusable(image_client, capsys, log):
    image_client(make_response([b"kein Bild"]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 1
    assert "kein lesbares Bild" in capsys.readouterr().err
    assert len(log.entries()) == 1


def test_existing_output_means_no_call_and_no_log_line(image_client, log, tmp_path):
    (tmp_path / "work" / "bild.webp").write_bytes(b"alt")
    client = image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 1
    client.images.generate.assert_not_called()
    assert log.entries() == []


def test_failed_call_writes_no_log_line(image_client, log):
    request = httpx.Request("POST", "https://api.openai.com/v1/images/generations")
    image_client(error=openai.APIConnectionError(request=request))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 1
    assert log.entries() == []


def test_unwritable_log_stops_before_the_call(image_client, capsys, tmp_path, monkeypatch):
    (tmp_path / "blockiert").write_text("eine Datei, kein Verzeichnis")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "blockiert"))
    client = image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 1
    err = capsys.readouterr().err
    assert "Das Kostenlog" in err and "nicht beschreibbar" in err
    assert err.count("\n") == 1
    client.images.generate.assert_not_called()


def test_broken_log_stops_before_the_call(image_client, capsys, log):
    log.path.parent.mkdir(parents=True)
    log.path.write_text("fremde,datei\n", encoding="utf-8")
    client = image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 1
    assert "kein Kostenlog von k-bilder" in capsys.readouterr().err
    client.images.generate.assert_not_called()


def test_failing_log_append_keeps_the_images_and_ends_with_error(
    image_client, capsys, log, monkeypatch, tmp_path
):
    def broken(self, entry):
        raise CostLogError(f"Das Kostenlog {self.path} ließ sich nicht schreiben: Ein-/Ausgabefehler")

    monkeypatch.setattr(costs.CostLog, "append", broken)
    image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 1
    out, err = capsys.readouterr()
    assert (tmp_path / "work" / "bild.webp").exists()
    assert out.splitlines()[0] == str(tmp_path / "work" / "bild.webp")
    assert err.startswith("k-bilder: Warnung: Das Kostenlog")
    assert "fehlen im Log" in err
    assert err.count("\n") == 1


# --- k-bilder costs ---------------------------------------------------------


def test_costs_without_log(capsys, tmp_path):
    assert cli.main(["costs"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "Monat 2026-12: 0.0000 von 108.00 USD (noch frei: 108.0000 USD)"
    assert f"Kostenlog: {tmp_path / 'state' / 'k-bilder' / 'costs.csv'}" in out
    assert "Noch keine Aufrufe im Kostenlog." in out
    assert not (tmp_path / "state" / "k-bilder").exists()


def test_costs_shows_month_against_limit_and_summaries(capsys, log):
    log.append(entry(month="2026-11", usd="1.25"))
    log.append(entry(month="2026-12", usd="0.5", model="gpt-image-2.6-flare"))
    log.append(entry(month="2026-12", usd="0.25"))
    assert cli.main(["costs"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "Monat 2026-12: 0.7500 von 108.00 USD (noch frei: 107.2500 USD)"
    assert "Je Monat:" in out
    assert "  2026-11  1.2500 USD  1 Aufruf" in out
    assert "  2026-12  0.7500 USD  2 Aufrufe" in out
    assert "Je Modell:" in out
    assert "  gpt-image-2.6-flare  0.5000 USD  1 Aufruf" in out
    assert "  gpt-image-2.6-sunburst  1.5000 USD  2 Aufrufe" in out


def test_costs_points_out_calls_with_unknown_costs(capsys, log):
    log.append(entry(usd="0.5"))
    log.append(entry(usd="0", note="unbekannt", tokens=False))
    log.append(entry(usd="0", note="unbekannt", tokens=False))
    log.append(entry(usd="0.1", note="geschätzt"))
    log.append(entry(month="2026-10", usd="0", note="unbekannt", tokens=False))
    assert cli.main(["costs"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[1] == (
        "  Darin 2 Aufrufe mit unbekannten Kosten (ohne usage, mit 0 USD gezählt) "
        "und 1 Aufruf mit geschätzten Kosten. Die Summe kann zu niedrig sein."
    )
    assert "  2026-12  0.6000 USD  4 Aufrufe  (davon 2 unbekannt, 1 geschätzt)" in out
    assert "  2026-10  0.0000 USD  1 Aufruf  (davon 1 unbekannt)" in out


def test_costs_json(capsys, log):
    log.append(entry(usd="0.5"))
    log.append(entry(usd="0", note="unbekannt", tokens=False))
    log.append(entry(month="2026-11", usd="2"))
    assert cli.main(["costs", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["monat"] == "2026-12"
    assert report["monatssumme_usd"] == 0.5
    assert report["limit_usd"] == 108.0
    assert report["limit_erreicht"] is False
    assert report["aufrufe_unbekannt"] == 1
    assert report["aufrufe_geschaetzt"] == 0
    assert report["je_monat"] == [
        {"monat": "2026-11", "usd": 2.0, "aufrufe": 1, "unbekannt": 0, "geschaetzt": 0},
        {"monat": "2026-12", "usd": 0.5, "aufrufe": 2, "unbekannt": 1, "geschaetzt": 0},
    ]
    assert report["je_modell"][0]["modell"] == "gpt-image-2.6-sunburst"
    assert "aufrufe" not in report


def test_costs_for_one_month(capsys, log):
    log.append(entry(month="2026-11", usd="1.25"))
    log.append(entry(month="2026-11", usd="0", note="unbekannt", tokens=False))
    log.append(entry(month="2026-12", usd="0.5"))
    assert cli.main(["costs", "--monat", "2026-11"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert "Aufrufe im Monat 2026-11: 2 Aufrufe, 1.2500 USD" in out
    calls = [line for line in out if line.startswith("  2026-11-05T")]
    assert len(calls) == 2
    assert "1.2500 USD" in calls[0]
    assert "Kosten unbekannt" in calls[1]
    assert "Je Monat:" not in out


def test_costs_for_one_month_json(capsys, log):
    log.append(entry(month="2026-11", usd="1.25"))
    assert cli.main(["costs", "--monat", "2026-11", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["aufrufe"]["monat"] == "2026-11"
    assert report["aufrufe"]["liste"][0]["usd"] == 1.25
    assert report["aufrufe"]["liste"][0]["tokens"] == {"text_input": 21, "bild_input": 0, "output": 824}


def test_costs_for_month_without_calls(capsys, log):
    log.append(entry())
    assert cli.main(["costs", "--monat", "2026-01"]) == 0
    assert "Keine Aufrufe im Monat 2026-01." in capsys.readouterr().out


def test_costs_when_limit_is_reached(capsys, log, write_config):
    write_config("limit_usd = 1\n")
    log.append(entry(usd="1"))
    assert cli.main(["costs"]) == 0
    assert "(Limit erreicht, es werden keine Bilder erzeugt)" in capsys.readouterr().out


@pytest.mark.parametrize("value", ["2026-13", "12-2026", "2026", "2026-1"])
def test_costs_with_invalid_month(capsys, value):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["costs", "--monat", value])
    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert "Argument --monat: erwartet einen Monat als JJJJ-MM" in err
    assert "Traceback" not in err


def test_costs_with_broken_log_is_one_line(capsys, log):
    log.path.parent.mkdir(parents=True)
    log.path.write_bytes(b"\xff")
    assert cli.main(["costs"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("k-bilder: Das Kostenlog")
    assert err.count("\n") == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root darf alles lesen")
def test_costs_with_unreadable_log(capsys, log):
    log.append(entry())
    log.path.chmod(0)
    try:
        assert cli.main(["costs"]) == 1
    finally:
        log.path.chmod(0o600)
    assert "nicht lesbar: keine Berechtigung" in capsys.readouterr().err
