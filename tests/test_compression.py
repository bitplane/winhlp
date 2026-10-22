"""Known streams for the public decompression API."""

import pytest

from winhlp.lib.compression import decompress
from winhlp.lib.picture import _unpack


@pytest.mark.parametrize(
    "compressed, expected",
    [
        (b"\x00\x03A", b"AAA"),
        (b"\x00\x82AB\x03C", b"ABCCC"),
        (b"\x00\x00\x03A", b"AAA"),
        (b"", b""),
    ],
)
def test_combined_compression_decodes_lz77_before_runs(compressed, expected):
    assert decompress(3, compressed) == expected
    assert _unpack(3, compressed) == expected
