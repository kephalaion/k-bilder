"""Größen, Formate und Ausgabepfade ohne API."""

import os
from pathlib import Path

import pytest

from k_bilder import images
from k_bilder.errors import ImageError, InputError

from conftest import make_image


@pytest.mark.parametrize(
    "text, expected",
    [
        ("auto", "auto"),
        ("AUTO", "auto"),
        ("1024x1024", "1024x1024"),
        ("1536X1024", "1536x1024"),
        (" 1024x1536 ", "1024x1536"),
        ("2K", "2048x2048"),
        ("2k", "2048x2048"),
        ("4K", "3840x2160"),
        ("3840x2160", "3840x2160"),  # genau die Höchstzahl an Pixeln
        ("2400x800", "2400x800"),  # genau 3:1
        ("1024x640", "1024x640"),  # genau die Mindestzahl an Pixeln
    ],
)
def test_valid_sizes(text, expected):
    assert images.parse_size(text) == expected


@pytest.mark.parametrize(
    "text, rule",
    [
        ("1000x1000", "Vielfache von 16"),
        ("1024x1000", "Vielfache von 16"),
        ("4096x1024", "länger als 3840 px"),
        ("2464x816", "Seitenverhältnis"),
        ("3200x1056", "Seitenverhältnis"),
        ("512x512", "655.360 bis 8.294.400 Pixel"),
        ("3840x2176", "655.360 bis 8.294.400 Pixel"),
        ("0x1024", "länger als 0 px"),
        ("groß", "erwartet auto, 2K, 4K oder BREITExHÖHE"),
        ("1024x", "erwartet auto"),
        ("-1024x1024", "erwartet auto"),
        ("1024 x 1024", "erwartet auto"),
        ("8K", "erwartet auto"),
    ],
)
def test_invalid_size_names_the_rule(text, rule):
    with pytest.raises(InputError) as excinfo:
        images.parse_size(text)
    assert rule in str(excinfo.value)


@pytest.mark.parametrize(
    "name, requested, expected",
    [
        ("bild.webp", None, "webp"),
        ("bild.png", None, "png"),
        ("bild.jpg", None, "jpeg"),
        ("bild.JPEG", None, "jpeg"),
        ("bild", None, "webp"),
        ("bild", "png", "png"),
        ("bild.png", "png", "png"),
        ("bild.jpg", "jpeg", "jpeg"),
    ],
)
def test_format_follows_extension(name, requested, expected):
    assert images.resolve_format(Path(name), requested) == expected


def test_format_that_contradicts_extension_is_rejected():
    with pytest.raises(InputError) as excinfo:
        images.resolve_format(Path("bild.png"), "webp")
    assert "passt nicht zum Format webp" in str(excinfo.value)


def test_unknown_extension_is_rejected():
    with pytest.raises(InputError) as excinfo:
        images.resolve_format(Path("bild.gif"), None)
    assert "Unbekannte Endung '.gif'" in str(excinfo.value)


def test_variant_names():
    assert images.output_paths(Path("out/bild.webp"), 1) == [Path("out/bild.webp")]
    assert images.output_paths(Path("out/bild.webp"), 3) == [
        Path("out/bild-1.webp"),
        Path("out/bild-2.webp"),
        Path("out/bild-3.webp"),
    ]
    assert images.output_paths(Path("bild"), 2) == [Path("bild-1"), Path("bild-2")]


def test_prepare_outputs_creates_missing_directories(tmp_path):
    target = tmp_path / "a" / "b" / "bild.webp"
    images.prepare_outputs([target], force=False)
    assert target.parent.is_dir()
    assert not target.exists()


def test_prepare_outputs_refuses_existing_file(tmp_path):
    target = tmp_path / "bild.webp"
    target.write_bytes(b"alt")
    with pytest.raises(InputError) as excinfo:
        images.prepare_outputs([target], force=False)
    assert "schon vorhanden" in str(excinfo.value)
    assert "--force" in str(excinfo.value)
    images.prepare_outputs([target], force=True)


def test_prepare_outputs_refuses_dangling_symlink(tmp_path):
    target = tmp_path / "bild.webp"
    target.symlink_to(tmp_path / "nirgends")
    with pytest.raises(InputError):
        images.prepare_outputs([target], force=False)


def test_prepare_outputs_refuses_directory(tmp_path):
    with pytest.raises(InputError) as excinfo:
        images.prepare_outputs([tmp_path], force=True)
    assert "ist ein Verzeichnis" in str(excinfo.value)


def test_prepare_outputs_with_file_in_the_path(tmp_path):
    (tmp_path / "datei").write_text("x")
    with pytest.raises(InputError) as excinfo:
        images.prepare_outputs([tmp_path / "datei" / "bild.webp"], force=False)
    assert "Ein Teil des Pfads ist eine Datei" in str(excinfo.value)


@pytest.mark.skipif(os.geteuid() == 0, reason="root darf überall schreiben")
def test_prepare_outputs_with_read_only_directory(tmp_path):
    locked = tmp_path / "gesperrt"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        with pytest.raises(InputError) as excinfo:
            images.prepare_outputs([locked / "bild.webp"], force=False)
        assert "lässt sich nicht schreiben" in str(excinfo.value)
    finally:
        locked.chmod(0o700)


def test_write_file_without_force_never_overwrites(tmp_path):
    target = tmp_path / "bild.webp"
    target.write_bytes(b"alt")
    with pytest.raises(ImageError) as excinfo:
        images.write_file(target, b"neu", force=False)
    assert "inzwischen vorhanden" in str(excinfo.value)
    assert target.read_bytes() == b"alt"


def test_write_file_with_force_replaces_and_keeps_normal_mode(tmp_path):
    target = tmp_path / "bild.webp"
    target.write_bytes(b"alt")
    images.write_file(target, b"neu", force=True)
    assert target.read_bytes() == b"neu"
    mask = os.umask(0)
    os.umask(mask)
    assert target.stat().st_mode & 0o777 == 0o666 & ~mask
    assert not list(tmp_path.glob(".*"))  # keine vorläufige Datei übrig


def test_decode_rejects_invalid_base64():
    with pytest.raises(ImageError):
        images.decode("kein base64!")


def test_to_format_keeps_matching_data():
    data = make_image("WEBP")
    assert images.to_format(data, "webp", 80) is data


@pytest.mark.parametrize("fmt, pillow", [("webp", "WEBP"), ("png", "PNG"), ("jpeg", "JPEG")])
def test_to_format_converts_other_format(fmt, pillow):
    from PIL import Image
    import io

    source = make_image("PNG" if fmt != "png" else "WEBP", transparent=True)
    converted = images.to_format(source, fmt, 80)
    assert Image.open(io.BytesIO(converted)).format == pillow


def test_to_format_rejects_non_image():
    with pytest.raises(ImageError) as excinfo:
        images.to_format(b"kein Bild", "webp", 80)
    assert "kein lesbares Bild" in str(excinfo.value)


@pytest.mark.parametrize(
    "size, expected",
    [((1536, 768), "1536x768"), ((1024, 1024), "1024x1024"), ((1000, 700), None), ((40, 30), None)],
)
def test_fitting_size(size, expected):
    assert images.fitting_size(size) == expected
