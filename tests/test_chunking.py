import pytest

from backend.chunking import split_text


def test_split_text_keeps_overlap_and_covers_text():
    chunks = split_text("abcdefghij", chunk_size=4, overlap=1)

    assert chunks == ["abcd", "defg", "ghij", "j"]


@pytest.mark.parametrize("size,overlap", [(0, 0), (4, -1), (4, 4)])
def test_split_text_rejects_invalid_sizes(size, overlap):
    with pytest.raises(ValueError):
        split_text("text", chunk_size=size, overlap=overlap)
