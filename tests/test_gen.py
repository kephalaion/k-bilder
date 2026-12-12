"""k-bilder gen mit gemocktem Client: Aufruf, Ausgabe, Stufen, Prüfungen vor dem Aufruf."""

import csv
import importlib
import io
import json

import openai
import pytest

from k_bilder import cli

from conftest import REAL_USAGE, SECRET, make_image, make_response

try:  # Das SDK baut ab Version 3 auf httpx2, davor auf httpx.
    httpx = importlib.import_module("httpx2")
except ImportError:
    httpx = importlib.import_module("httpx")


def gen(*args):
    return cli.main(["gen", *args])


def assert_one_error_line(err):
    assert err.startswith("k-bilder: ")
    assert err.count("\n") == 1
    assert "Traceback" not in err
    assert SECRET not in err


def test_gen_writes_webp_and_reports(image_client, capsys, tmp_path):
    picture = make_image("WEBP")
    client = image_client(make_response([picture], size="1024x1024", quality="high"))
    assert gen("-o", "bild.webp", "--prompt", "Ein roter Ball") == 0
    target = tmp_path / "work" / "bild.webp"
    assert target.read_bytes() == picture
    client.images.generate.assert_called_once_with(
        model="gpt-image-2.6-sunburst",
        prompt="Ein roter Ball",
        size="auto",
        quality="high",
        output_format="webp",
        output_compression=80,
        n=1,
    )
    out, err = capsys.readouterr()
    lines = out.splitlines()
    assert lines[0] == str(target)
    assert "Modell gpt-image-2.6-sunburst" in lines[1]
    assert "Größe 1024x1024" in lines[1]
    assert "Qualität high" in lines[1]
    assert err == ""


def test_gen_json(image_client, capsys, tmp_path):
    image_client(make_response([make_image("PNG")]))
    assert gen("-o", "out/bild.png", "--prompt", "x", "--json") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["dateien"] == [str(tmp_path / "work" / "out" / "bild.png")]
    assert result["modell"] == "gpt-image-2.6-sunburst"
    assert result["groesse"] == "auto"
    assert result["qualitaet"] == "high"
    assert result["format"] == "png"


@pytest.mark.parametrize(
    "name, fmt, compression",
    [("bild.png", "png", None), ("bild.jpg", "jpeg", 80), ("bild.JPEG", "jpeg", 80), ("bild", "webp", 80)],
)
def test_format_follows_extension(image_client, name, fmt, compression):
    pillow = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[fmt]
    client = image_client(make_response([make_image(pillow)]))
    assert gen("-o", name, "--prompt", "x") == 0
    kwargs = client.images.generate.call_args.kwargs
    assert kwargs["output_format"] == fmt
    assert kwargs.get("output_compression") == compression


def test_format_and_compression_flags(image_client):
    client = image_client(make_response([make_image("JPEG")]))
    assert gen("-o", "bild", "--prompt", "x", "--format", "jpeg", "--compression", "55") == 0
    kwargs = client.images.generate.call_args.kwargs
    assert kwargs["output_format"] == "jpeg"
    assert kwargs["output_compression"] == 55


def test_size_shortcut_is_resolved(image_client):
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt", "x", "--size", "4K") == 0
    assert client.images.generate.call_args.kwargs["size"] == "3840x2160"


def test_variants_get_a_counter(image_client, capsys, tmp_path):
    pictures = [make_image(size=(16, 16)), make_image(size=(24, 24))]
    client = image_client(make_response(pictures))
    assert gen("-o", "bild.webp", "--prompt", "x", "-n", "2") == 0
    assert client.images.generate.call_args.kwargs["n"] == 2
    work = tmp_path / "work"
    assert (work / "bild-1.webp").read_bytes() == pictures[0]
    assert (work / "bild-2.webp").read_bytes() == pictures[1]
    assert not (work / "bild.webp").exists()
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == [str(work / "bild-1.webp"), str(work / "bild-2.webp")]
    # Das Kostenlog nennt die geschriebenen Dateien, nicht den Grundnamen von -o.
    with open(tmp_path / "state" / "k-bilder" / "costs.csv", encoding="utf-8") as handle:
        row = next(csv.DictReader(handle))
    assert row["anzahl"] == "2"
    assert row["ausgabepfad"] == f"{work / 'bild-1.webp'}; {work / 'bild-2.webp'}"


def test_missing_directories_are_created(image_client, tmp_path):
    image_client(make_response([make_image()]))
    assert gen("-o", "a/b/c/bild.webp", "--prompt", "x") == 0
    assert (tmp_path / "work" / "a" / "b" / "c" / "bild.webp").is_file()


def test_other_format_from_the_api_is_converted(image_client, tmp_path):
    from PIL import Image

    image_client(make_response([make_image("PNG")]))
    assert gen("-o", "bild.webp", "--prompt", "x") == 0
    assert Image.open(tmp_path / "work" / "bild.webp").format == "WEBP"


@pytest.mark.parametrize(
    "args, model, quality",
    [
        ([], "gpt-image-2.6-sunburst", "high"),
        (["--stufe", "guenstig"], "gpt-image-2.6-flare", "low"),
        (["--stufe", "guenstig", "--quality", "medium"], "gpt-image-2.6-flare", "medium"),
        (["--stufe", "guenstig", "--model", "gpt-image-2"], "gpt-image-2", "low"),
        (["--model", "gpt-image-2", "--quality", "max"], "gpt-image-2", "max"),
    ],
)
def test_tier_and_overrides(image_client, args, model, quality):
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt", "x", *args) == 0
    kwargs = client.images.generate.call_args.kwargs
    assert (kwargs["model"], kwargs["quality"]) == (model, quality)


def test_default_tier_and_own_tier_from_config(image_client, write_config):
    write_config(
        'default_tier = "eigen"\n[tiers.eigen]\nmodel = "gpt-image-2.5-flare"\nquality = "medium"\n'
    )
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt", "x") == 0
    kwargs = client.images.generate.call_args.kwargs
    assert (kwargs["model"], kwargs["quality"]) == ("gpt-image-2.5-flare", "medium")


def test_unknown_tier(image_client, capsys):
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt", "x", "--stufe", "mittel") == 1
    err = capsys.readouterr().err
    assert "Die Stufe 'mittel' gibt es nicht; vorhanden: guenstig, hoch." in err
    assert_one_error_line(err)
    client.images.generate.assert_not_called()


@pytest.mark.parametrize(
    "args, message",
    [
        (["--size", "1000x1000"], "Vielfache von 16"),
        (["--format", "png"], "passt nicht zum Format png"),
        (["--compression", "50", "-o", "bild.png"], "--compression gilt nur für webp und jpeg"),
        (["-o", "bild.gif"], "Unbekannte Endung"),
        (["-o", "verzeichnis/"], "nennt ein Verzeichnis"),
        (["-o", " "], "Der Ausgabepfad (-o) ist leer"),
        (["--model", " "], "--model darf nicht leer sein"),
    ],
)
def test_local_checks_happen_before_the_call(image_client, capsys, args, message):
    client = image_client(make_response([make_image()]))
    argv = ["-o", "bild.webp", "--prompt", "x", *args]
    assert gen(*argv) == 1
    err = capsys.readouterr().err
    assert message in err
    assert_one_error_line(err)
    client.images.generate.assert_not_called()


def test_existing_output_is_not_overwritten(image_client, capsys, tmp_path):
    target = tmp_path / "work" / "bild.webp"
    target.write_bytes(b"alt")
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt", "x") == 1
    err = capsys.readouterr().err
    assert "schon vorhanden" in err
    assert_one_error_line(err)
    assert target.read_bytes() == b"alt"
    client.images.generate.assert_not_called()


def test_existing_variant_is_not_overwritten(image_client, tmp_path):
    (tmp_path / "work" / "bild-2.webp").write_bytes(b"alt")
    client = image_client(make_response([make_image(), make_image()]))
    assert gen("-o", "bild.webp", "--prompt", "x", "-n", "2") == 1
    client.images.generate.assert_not_called()


def test_force_overwrites(image_client, tmp_path):
    target = tmp_path / "work" / "bild.webp"
    target.write_bytes(b"alt")
    picture = make_image()
    image_client(make_response([picture]))
    assert gen("-o", "bild.webp", "--prompt", "x", "--force") == 0
    assert target.read_bytes() == picture


@pytest.mark.parametrize(
    "args, message",
    [
        (["-n", "0"], "Argument -n: muss zwischen 1 und 10 liegen, ist aber 0"),
        (["-n", "11"], "muss zwischen 1 und 10 liegen"),
        (["-n", "zwei"], "keine ganze Zahl: 'zwei'"),
        (["--compression", "101"], "muss zwischen 0 und 100 liegen"),
        (["--quality", "super"], "ungültige Auswahl 'super'"),
        (["--format", "gif"], "ungültige Auswahl 'gif'"),
    ],
)
def test_invalid_flags_are_reported_in_german(capsys, args, message):
    with pytest.raises(SystemExit) as excinfo:
        gen("-o", "bild.webp", "--prompt", "x", *args)
    assert excinfo.value.code == 2
    err = capsys.readouterr().err
    assert message in err
    assert "Traceback" not in err


def test_prompt_is_required(capsys):
    with pytest.raises(SystemExit):
        gen("-o", "bild.webp")
    assert "eines der Argumente --prompt --prompt-file ist nötig" in capsys.readouterr().err


def test_prompt_file(image_client, tmp_path):
    prompt_file = tmp_path / "prompt.txt"
    prompt_file.write_bytes("﻿Ein Bild\nmit Umlauten: äöü\n".encode("utf-8"))
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt-file", str(prompt_file)) == 0
    assert client.images.generate.call_args.kwargs["prompt"] == "Ein Bild\nmit Umlauten: äöü"


def test_prompt_file_in_utf16(image_client, tmp_path):
    prompt_file = tmp_path / "prompt.txt"
    prompt_file.write_bytes("Größe".encode("utf-16"))
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt-file", str(prompt_file)) == 0
    assert client.images.generate.call_args.kwargs["prompt"] == "Größe"


def test_prompt_from_stdin(image_client, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO("Von stdin\n".encode())))
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt-file", "-") == 0
    assert client.images.generate.call_args.kwargs["prompt"] == "Von stdin"


@pytest.mark.parametrize(
    "content, message",
    [
        (b"", "ist leer"),
        (b"  \n\t", "ist leer"),
        (b"\xff\xfe\x00", "nicht in UTF-8 kodiert"),
        (b"kaputt \xc3", "nicht in UTF-8 kodiert"),
    ],
)
def test_bad_prompt_file(image_client, capsys, tmp_path, content, message):
    prompt_file = tmp_path / "prompt.txt"
    prompt_file.write_bytes(content)
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt-file", str(prompt_file)) == 1
    err = capsys.readouterr().err
    assert message in err
    assert_one_error_line(err)
    client.images.generate.assert_not_called()


@pytest.mark.parametrize("name, message", [("fehlt.txt", "nicht vorhanden"), (".", "ist ein Verzeichnis")])
def test_unreadable_prompt_file(image_client, capsys, name, message):
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt-file", name) == 1
    err = capsys.readouterr().err
    assert "Prompt-Datei" in err and message in err
    assert_one_error_line(err)
    client.images.generate.assert_not_called()


def test_empty_prompt(image_client, capsys):
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt", "  ") == 1
    assert "Der Prompt aus --prompt ist leer." in capsys.readouterr().err
    client.images.generate.assert_not_called()


def test_prompt_with_undecodable_bytes(image_client, capsys):
    client = image_client(make_response([make_image()]))
    assert gen("-o", "bild.webp", "--prompt", "kaputt \udcff") == 1
    assert "kein gültiges UTF-8" in capsys.readouterr().err
    client.images.generate.assert_not_called()


def test_api_error_is_one_line_and_writes_nothing(image_client, capsys, tmp_path):
    request = httpx.Request("POST", "https://api.openai.com/v1/images/generations")
    response = httpx.Response(400, request=request)
    error = openai.BadRequestError(
        "Your request was rejected by the safety system.",
        response=response,
        body={"message": "Your request was rejected by the safety system.", "code": "moderation_blocked"},
    )
    image_client(error=error)
    assert gen("-o", "bild.webp", "--prompt", "x") == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert "HTTP 400, Code moderation_blocked" in err
    assert "rejected by the safety system" in err
    assert_one_error_line(err)
    assert not (tmp_path / "work" / "bild.webp").exists()


def test_api_error_quoting_the_key_is_withheld(image_client, capsys):
    request = httpx.Request("POST", "https://api.openai.com/v1/images/generations")
    error = openai.InternalServerError(
        f"kaputt {SECRET}", response=httpx.Response(500, request=request), body=None
    )
    image_client(error=error)
    assert gen("-o", "bild.webp", "--prompt", "x") == 1
    err = capsys.readouterr().err
    assert "wird nicht gezeigt" in err
    assert_one_error_line(err)
    assert "GEHEIM" not in err


@pytest.mark.parametrize(
    "data, message",
    [
        ([], "enthält kein Bild"),
        ([{"b64_json": None, "url": "https://example.com/x.png"}], "ohne Daten"),
        ([{"b64_json": "kein base64!"}], "kein gültiges base64-Bild"),
        ([{"b64_json": "a2VpbiBCaWxk"}], "kein lesbares Bild"),
    ],
)
def test_unusable_response_is_one_line(image_client, capsys, tmp_path, data, message):
    from openai.types import ImagesResponse

    response = {"created": 1, "data": data, "usage": REAL_USAGE}
    image_client(ImagesResponse.model_validate(response))
    assert gen("-o", "bild.webp", "--prompt", "x") == 1
    err = capsys.readouterr().err
    assert message in err
    assert_one_error_line(err)
    assert not (tmp_path / "work" / "bild.webp").exists()


def test_size_and_quality_from_the_answer_are_checked(image_client, capsys):
    # Das SDK baut Antworten ohne Prüfung der Werte (construct); ein Proxy kann
    # also beliebigen Text in size und quality liefern.
    response = make_response([make_image()])
    setattr(response, "size", "1024x1024\nboese")
    setattr(response, "quality", "\x1b[31m")
    image_client(response)
    assert gen("-o", "bild.webp", "--prompt", "x", "--json") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["groesse"] == "auto"
    assert result["qualitaet"] == "high"


def test_gen_help_is_german(capsys):
    with pytest.raises(SystemExit):
        gen("--help")
    out = capsys.readouterr().out
    assert out.startswith("Aufruf: k-bilder gen")
    assert "Optionen:" in out
    assert "usage" not in out
