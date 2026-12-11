"""Transparenz (--transparent) und k-bilder sticker."""

import io
import json

import pytest
from PIL import Image

from k_bilder import cli, costs, images

from conftest import SECRET, make_image, make_response


def opened(data):
    return Image.open(io.BytesIO(data))


def logged(tmp_path):
    return costs.CostLog(tmp_path / "state" / "k-bilder" / "costs.csv").entries()


# --- Bausteine --------------------------------------------------------------


@pytest.mark.parametrize(
    "data, expected",
    [
        (make_image("PNG", transparent=True), True),
        (make_image("WEBP", transparent=True), True),
        (make_image("PNG", mode="RGBA"), False),  # Alpha-Kanal, aber alles deckend
        (make_image("PNG", mode="RGB"), False),
        (make_image("JPEG"), False),
    ],
)
def test_has_transparent_pixels(data, expected):
    assert images.has_transparent_pixels(opened(data)) is expected


def test_sticker_keeps_the_alpha_channel():
    sticker = opened(images.to_sticker(opened(make_image("PNG", size=(1024, 1024), transparent=True))))
    assert sticker.format == "WEBP"
    assert sticker.size == (512, 512)
    assert sticker.mode == "RGBA"
    alpha = sticker.getchannel("A")
    assert alpha.getpixel((10, 256)) == 0  # linke Hälfte durchsichtig
    assert alpha.getpixel((500, 256)) == 255  # rechte Hälfte deckend


@pytest.mark.parametrize("size", [(1536, 1024), (100, 300), (64, 64)])
def test_sticker_of_other_shapes_is_fitted_and_centered(size):
    source = opened(make_image("PNG", size=size, mode="RGBA"))
    sticker = opened(images.to_sticker(source))
    assert sticker.size == (512, 512)
    # Ein ganz deckendes Bild speichert WebP ohne Alpha-Kanal.
    alpha = sticker.convert("RGBA").getchannel("A")
    assert alpha.getpixel((256, 256)) == 255
    if size[0] != size[1]:
        # Der Rand, den das Bild nicht füllt, ist durchsichtig.
        corner = (0, 0)
        assert alpha.getpixel(corner) == 0


# --- --transparent bei gen und edit -----------------------------------------


def test_gen_transparent_sends_background_and_keeps_the_image(image_client, tmp_path):
    picture = make_image("PNG", transparent=True)
    client = image_client(make_response([picture]))
    assert cli.main(["gen", "-o", "logo.png", "--prompt", "Logo", "--transparent"]) == 0
    kwargs = client.images.generate.call_args.kwargs
    assert kwargs["background"] == "transparent"
    assert kwargs["output_format"] == "png"
    assert (tmp_path / "work" / "logo.png").read_bytes() == picture


def test_gen_without_transparent_sends_no_background(image_client):
    client = image_client(make_response([make_image()]))
    assert cli.main(["gen", "-o", "bild.webp", "--prompt", "x"]) == 0
    assert "background" not in client.images.generate.call_args.kwargs


@pytest.mark.parametrize("args", [["-o", "logo.jpg"], ["-o", "logo", "--format", "jpeg"]])
def test_transparent_jpeg_is_rejected_before_the_call(image_client, capsys, args):
    client = image_client(make_response([make_image("JPEG")]))
    assert cli.main(["gen", *args, "--prompt", "x", "--transparent"]) == 1
    err = capsys.readouterr().err
    assert "--transparent geht nur mit webp oder png, nicht mit jpeg." in err
    assert err.count("\n") == 1
    client.images.generate.assert_not_called()


def test_opaque_answer_fails_but_is_logged(image_client, capsys, tmp_path):
    image_client(make_response([make_image("WEBP", mode="RGBA")]))
    assert cli.main(["gen", "-o", "logo.webp", "--prompt", "x", "--transparent"]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert "hat keine durchsichtigen Pixel" in err
    assert "nicht gespeichert" in err
    assert err.count("\n") == 1
    assert not (tmp_path / "work" / "logo.webp").exists()
    assert len(logged(tmp_path)) == 1


def test_one_opaque_variant_means_no_file_at_all(image_client, tmp_path):
    pictures = [make_image("PNG", transparent=True), make_image("PNG", mode="RGB")]
    image_client(make_response(pictures))
    assert cli.main(["gen", "-o", "logo.png", "--prompt", "x", "-n", "2", "--transparent"]) == 1
    assert list((tmp_path / "work").iterdir()) == []


def test_edit_transparent(image_client, tmp_path):
    (tmp_path / "work" / "a.png").write_bytes(make_image("PNG"))
    client = image_client(make_response([make_image("PNG", transparent=True)]))
    argv = ["edit", "-o", "frei.png", "--prompt", "Hintergrund weg", "--image", "a.png"]
    assert cli.main([*argv, "--transparent"]) == 0
    assert client.images.edit.call_args.kwargs["background"] == "transparent"


# --- sticker ----------------------------------------------------------------


def test_sticker(image_client, capsys, tmp_path):
    client = image_client(make_response([make_image("PNG", size=(1024, 1024), transparent=True)]))
    assert cli.main(["sticker", "-o", "sticker/katze.webp", "--prompt", "Katze", "--json"]) == 0
    client.images.generate.assert_called_once_with(
        model="gpt-image-2.6-sunburst",
        prompt="Katze",
        size="1024x1024",
        quality="high",
        output_format="png",
        background="transparent",
        n=1,
    )
    target = tmp_path / "work" / "sticker" / "katze.webp"
    sticker = Image.open(target)
    assert sticker.format == "WEBP"
    assert sticker.size == (512, 512)
    assert sticker.mode == "RGBA"
    assert sticker.getchannel("A").getextrema()[0] == 0
    result = json.loads(capsys.readouterr().out)
    assert result["dateien"] == [str(target)]
    assert result["format"] == "webp"
    assert logged(tmp_path)[0].command == "sticker"


def test_sticker_with_tier(image_client):
    client = image_client(make_response([make_image("PNG", transparent=True)]))
    assert cli.main(["sticker", "-o", "s.webp", "--prompt", "x", "--stufe", "guenstig"]) == 0
    kwargs = client.images.generate.call_args.kwargs
    assert (kwargs["model"], kwargs["quality"]) == ("gpt-image-2.6-flare", "low")


@pytest.mark.parametrize("name", ["katze.png", "katze", "katze.webp.png"])
def test_sticker_needs_webp_ending(image_client, capsys, name):
    client = image_client(make_response([make_image("PNG", transparent=True)]))
    assert cli.main(["sticker", "-o", name, "--prompt", "x"]) == 1
    err = capsys.readouterr().err
    assert "muss auf .webp enden" in err
    assert err.count("\n") == 1
    assert SECRET not in err
    client.images.generate.assert_not_called()


def test_sticker_upper_case_ending_is_fine(image_client, tmp_path):
    image_client(make_response([make_image("PNG", transparent=True)]))
    assert cli.main(["sticker", "-o", "KATZE.WEBP", "--prompt", "x"]) == 0
    assert (tmp_path / "work" / "KATZE.WEBP").exists()


def test_opaque_sticker_fails_but_is_logged(image_client, capsys, tmp_path):
    image_client(make_response([make_image("PNG", mode="RGB")]))
    assert cli.main(["sticker", "-o", "katze.webp", "--prompt", "x"]) == 1
    assert "hat keine durchsichtigen Pixel" in capsys.readouterr().err
    assert not (tmp_path / "work" / "katze.webp").exists()
    assert len(logged(tmp_path)) == 1


@pytest.mark.parametrize("flag", [["--size", "2K"], ["-n", "2"], ["--format", "png"], ["--transparent"]])
def test_sticker_has_no_picture_options(capsys, flag):
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["sticker", "-o", "katze.webp", "--prompt", "x", *flag])
    assert excinfo.value.code == 2
    assert "unbekannte Argumente" in capsys.readouterr().err


def test_sticker_help_is_german(capsys):
    with pytest.raises(SystemExit):
        cli.main(["sticker", "--help"])
    out = capsys.readouterr().out
    assert out.startswith("Aufruf: k-bilder sticker")
    assert "512x512" in out
    assert "usage" not in out
