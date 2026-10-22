import io
import struct

import pytest
from winhlp.lib.picture import decode_pictures

Image = pytest.importorskip("PIL.Image")


def _cword(value):
    return bytes([value << 1])


def _cdword(value):
    return struct.pack("<H", value << 1) if value < 32768 else struct.pack("<I", (value << 1) | 1)


def _lp_ddb(width, height, rows):
    pixels = b"".join(rows)
    header = (
        bytes([5, 0])  # DDB, uncompressed
        + _cdword(96)
        + _cdword(96)
        + _cword(1)
        + _cword(1)
        + _cdword(width)
        + _cdword(height)
        + _cdword(0)
        + _cdword(0)
        + _cdword(len(pixels))
        + _cdword(0)
    )
    picture_offset = 8  # from the start of this picture
    body = header + struct.pack("<LL", len(header) + picture_offset, 0) + pixels
    return struct.pack("<HHL", 0x506C, 1, 8) + body


def test_ddb_converts_to_upright_monochrome_bmp():
    # 10x3 monochrome DDB, WORD-aligned rows stored top-down; top row is white.
    raw = _lp_ddb(10, 3, [b"\xff\xc0", b"\x00\x00", b"\x00\x00"])
    (picture,) = decode_pictures(raw)

    image = Image.open(io.BytesIO(picture.data))
    image.load()
    assert image.size == (10, 3)
    rgb = image.convert("RGB")
    assert rgb.getpixel((0, 0)) == (255, 255, 255)
    assert rgb.getpixel((9, 0)) == (255, 255, 255)
    assert rgb.getpixel((0, 2)) == (0, 0, 0)


def test_runlen_zero_count_reads_next_byte_as_count():
    from winhlp.lib.picture import _shg_runlen

    # 0x00 is an empty run; helpdeco treats the following byte as the next count.
    assert _shg_runlen(b"\x00\x03\xaa\x82\x01\x02") == b"\xaa\xaa\xaa\x01\x02"


@pytest.mark.parametrize("width,height", [(20000, 20000), (4096, 4096)])
def test_rejects_tiny_picture_claiming_large_pixel_buffer(width, height):
    from winhlp.lib.internal_files.bitmap import BitmapFile

    raw = _lp_ddb(width, height, [])
    assert decode_pictures(raw) == []
    assert BitmapFile(filename="|bm0", raw_data=raw).bitmaps == []


def test_rejects_out_of_bounds_pixel_data():
    raw = bytearray(_lp_ddb(10, 1, [b"\xff\xc0"]))
    struct.pack_into("<L", raw, 28, 1000000)
    assert decode_pictures(raw) == []


def test_picture_decompression_limits_output(monkeypatch):
    from winhlp.lib import picture
    from winhlp.lib.compression import lz77_decompress

    monkeypatch.setattr(picture, "MAX_PICTURE_BYTES", 8)
    with pytest.raises(ValueError, match="size limit"):
        picture._unpack(1, b"\x7fA")
    with pytest.raises(ValueError, match="size limit"):
        lz77_decompress(b"\x02A\x00\xf0", max_output=8)
    with pytest.raises(ValueError, match="size limit"):
        lz77_decompress(b"\x00AB", max_output=1)


def test_container_limits_combined_picture_sizes_even_for_repeated_offsets(monkeypatch):
    from winhlp.lib import picture

    body = _lp_ddb(10, 1, [b"\xff\xc0"])[8:]
    raw = struct.pack("<HHIII", 0x506C, 3, 16, 16, 16) + body
    one_size = len(decode_pictures(raw)[0].data)
    monkeypatch.setattr(picture, "MAX_CONTAINER_BYTES", 2 * one_size)
    pictures = decode_pictures(raw)
    assert len(pictures) == 2
    assert pictures[0] is pictures[1]
    assert sum(len(item.data) for item in pictures) <= picture.MAX_CONTAINER_BYTES


def test_real_short_dib_is_padded_within_allocation_limits():
    from pathlib import Path

    # bm25 from PARITY.HLP produces 13,148 fewer pixel bytes than its header
    # advertises. Preserve the historic padding behavior for bounded images.
    raw = (Path(__file__).parent / "data/pictures/parity-bm25.shg").read_bytes()
    (picture,) = decode_pictures(raw)
    assert (picture.width, picture.height, picture.bit_count) == (669, 342, 4)
    with Image.open(io.BytesIO(picture.data)) as image:
        image.load()
        assert image.size == (669, 342)
    assert picture.data.endswith(b"\x00" * 13148)
