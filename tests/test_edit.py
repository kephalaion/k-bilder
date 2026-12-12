"""k-bilder edit mit gemocktem Client: Referenzbilder, Maske, Prüfungen vor dem Aufruf."""

import csv
import json

import pytest

from k_bilder import cli, images

from conftest import SECRET, make_image, make_response

EDIT_USAGE = {
    "input_tokens": 1221,
    "input_tokens_details": {"image_tokens": 1200, "text_tokens": 21},
    "output_tokens": 824,
    "total_tokens": 2045,
    "output_tokens_details": {"image_tokens": 824, "text_tokens": 0},
}


@pytest.fixture
def refs(tmp_path):
    """Schreibt Referenzbilder ins Arbeitsverzeichnis und gibt ihre Namen zurück."""

    def write(name, data):
        (tmp_path / "work" / name).write_bytes(data)
        return name

    return write


def edit(*args):
    return cli.main(["edit", *args])


def assert_one_error_line(err):
    assert err.startswith("k-bilder: ")
    assert err.count("\n") == 1
    assert "Traceback" not in err
    assert SECRET not in err


def test_edit_with_several_references_and_mask(image_client, refs, capsys, tmp_path):
    first = make_image("PNG", size=(40, 30))
    second = make_image("JPEG", size=(20, 20))
    mask = make_image("PNG", size=(40, 30), transparent=True)
    refs("a.png", first)
    refs("b.jpg", second)
    refs("maske.png", mask)
    result_image = make_image("WEBP")
    client = image_client(make_response([result_image], usage=EDIT_USAGE))
    argv = ["-o", "neu.webp", "--prompt", "Mach es blau", "--image", "a.png", "--image", "b.jpg"]
    assert edit(*argv, "--mask", "maske.png", "--json") == 0

    client.images.generate.assert_not_called()
    kwargs = client.images.edit.call_args.kwargs
    assert kwargs["image"] == [
        ("bild-1.png", first, "image/png"),
        ("bild-2.jpg", second, "image/jpeg"),
    ]
    assert kwargs["mask"] == ("maske.png", mask, "image/png")
    assert kwargs["prompt"] == "Mach es blau"
    assert kwargs["output_format"] == "webp"
    assert (tmp_path / "work" / "neu.webp").read_bytes() == result_image

    result = json.loads(capsys.readouterr().out)
    # 21 * 5 + 1200 * 8 + 824 * 30, je Million
    assert result["kosten_usd"] == pytest.approx(0.034425)
    assert result["tokens"] == {"text_input": 21, "bild_input": 1200, "output": 824}
    with open(tmp_path / "state" / "k-bilder" / "costs.csv", encoding="utf-8") as handle:
        row = next(csv.DictReader(handle))
    assert row["befehl"] == "edit"
    assert row["tokens_bild_input"] == "1200"
    assert row["usd"] == "0.034425"


def test_edit_with_one_reference_sends_one_file(image_client, refs):
    picture = make_image("WEBP")
    refs("a.webp", picture)
    client = image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "a.webp") == 0
    kwargs = client.images.edit.call_args.kwargs
    assert kwargs["image"] == ("bild-1.webp", picture, "image/webp")
    assert "mask" not in kwargs


def test_edit_without_size_takes_the_size_of_the_first_image(image_client, refs, capsys):
    refs("a.webp", make_image("WEBP", size=(1536, 768)))
    refs("b.png", make_image("PNG", size=(1024, 1024)))
    client = image_client(make_response([make_image()]))
    argv = ["-o", "neu.webp", "--prompt", "x", "--image", "a.webp", "--image", "b.png"]
    assert edit(*argv) == 0
    assert client.images.edit.call_args.kwargs["size"] == "1536x768"
    assert capsys.readouterr().err == ""


def test_edit_without_size_and_unusable_first_image_asks_for_auto(image_client, refs, capsys):
    refs("a.png", make_image("PNG", size=(1000, 700)))
    client = image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "a.png") == 0
    assert client.images.edit.call_args.kwargs["size"] == "auto"
    err = capsys.readouterr().err
    assert err.startswith("k-bilder: Warnung: ")
    assert "1000x700" in err
    assert err.count("\n") == 1


@pytest.mark.parametrize("size, sent", [("auto", "auto"), ("1024x1024", "1024x1024")])
def test_edit_with_size_keeps_it(image_client, refs, capsys, size, sent):
    refs("a.webp", make_image("WEBP", size=(1536, 768)))
    client = image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "a.webp", "--size", size) == 0
    assert client.images.edit.call_args.kwargs["size"] == sent
    assert capsys.readouterr().err == ""


def test_local_file_name_is_not_sent(image_client, refs):
    refs("geheimes projekt \udcff.png", make_image("PNG"))
    client = image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "geheimes projekt \udcff.png") == 0
    assert client.images.edit.call_args.kwargs["image"][0] == "bild-1.png"


def test_mask_with_wrong_size(image_client, refs, capsys):
    refs("a.png", make_image("PNG", size=(40, 30)))
    refs("maske.png", make_image("PNG", size=(30, 40), transparent=True))
    client = image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "a.png", "--mask", "maske.png") == 1
    err = capsys.readouterr().err
    assert "Die Maske maske.png ist 30x40 px groß, das erste Bild a.png aber 40x30 px" in err
    assert_one_error_line(err)
    client.images.edit.assert_not_called()


@pytest.mark.parametrize("fmt, mode", [("PNG", "RGB"), ("JPEG", "RGB"), ("PNG", "L")])
def test_mask_without_alpha(image_client, refs, capsys, fmt, mode):
    refs("a.png", make_image("PNG", size=(40, 30)))
    refs("maske", make_image(fmt, size=(40, 30), mode=mode))
    client = image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "a.png", "--mask", "maske") == 1
    err = capsys.readouterr().err
    assert "hat keinen Alpha-Kanal" in err
    assert_one_error_line(err)
    client.images.edit.assert_not_called()


def test_mask_with_transparency_colour_counts_as_alpha(image_client, refs):
    import io

    from PIL import Image

    palette = Image.new("P", (40, 30), 0)
    buffer = io.BytesIO()
    palette.save(buffer, "PNG", transparency=0)
    refs("a.png", make_image("PNG", size=(40, 30)))
    refs("maske.png", buffer.getvalue())
    image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "a.png", "--mask", "maske.png") == 0


@pytest.mark.parametrize(
    "setup, name, message",
    [
        (None, "fehlt.png", "Das Referenzbild fehlt.png ist nicht lesbar: nicht vorhanden"),
        ("dir", "ordner", "Das Referenzbild ordner ist ein Verzeichnis"),
        (b"kein Bild", "text.png", "Das Referenzbild text.png ist kein lesbares Bild"),
        ("gif", "bild.gif", "ist kein PNG-, JPEG- oder WebP-Bild (GIF)"),
    ],
)
def test_bad_reference_is_reported_before_the_call(
    image_client, refs, capsys, tmp_path, setup, name, message
):
    if setup == "dir":
        (tmp_path / "work" / name).mkdir()
    elif setup == "gif":
        refs(name, make_image("GIF", mode="P"))
    elif setup is not None:
        refs(name, setup)
    refs("gut.png", make_image("PNG"))
    client = image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "gut.png", "--image", name) == 1
    err = capsys.readouterr().err
    assert message in err
    assert_one_error_line(err)
    client.images.edit.assert_not_called()


def test_bad_mask_file_is_reported_before_the_call(image_client, refs, capsys):
    refs("a.png", make_image("PNG"))
    client = image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "a.png", "--mask", "fehlt.png") == 1
    err = capsys.readouterr().err
    assert "Die Maske fehlt.png ist nicht lesbar: nicht vorhanden" in err
    client.images.edit.assert_not_called()


def test_reference_larger_than_50_mb(image_client, refs, capsys, monkeypatch):
    monkeypatch.setattr(images, "MAX_REFERENCE_BYTES", 100)
    refs("gross.png", make_image("PNG", size=(64, 64)) + b"\0" * 200)
    client = image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "gross.png") == 1
    assert "ist größer als 50 MB" in capsys.readouterr().err
    client.images.edit.assert_not_called()


def test_at_most_16_references(image_client, refs, capsys):
    refs("a.png", make_image("PNG"))
    client = image_client(make_response([make_image()]))
    argv = ["-o", "neu.webp", "--prompt", "x"]
    for _ in range(17):
        argv += ["--image", "a.png"]
    assert edit(*argv) == 1
    assert "Zu viele Referenzbilder: 17, erlaubt sind höchstens 16." in capsys.readouterr().err
    client.images.edit.assert_not_called()
    argv = argv[:-2]
    assert edit(*argv) == 0
    assert len(client.images.edit.call_args.kwargs["image"]) == 16


def test_image_is_required(capsys):
    with pytest.raises(SystemExit) as excinfo:
        edit("-o", "neu.webp", "--prompt", "x")
    assert excinfo.value.code == 2
    assert "diese Argumente fehlen: --image" in capsys.readouterr().err


def test_edit_checks_output_before_the_call(image_client, refs, capsys, tmp_path):
    refs("a.png", make_image("PNG"))
    (tmp_path / "work" / "neu.webp").write_bytes(b"alt")
    client = image_client(make_response([make_image()]))
    assert edit("-o", "neu.webp", "--prompt", "x", "--image", "a.png") == 1
    assert "schon vorhanden" in capsys.readouterr().err
    client.images.edit.assert_not_called()


def test_edit_help_is_german(capsys):
    with pytest.raises(SystemExit):
        edit("--help")
    out = capsys.readouterr().out
    assert out.startswith("Aufruf: k-bilder edit")
    assert "Referenzbild" in out
    assert "usage" not in out
