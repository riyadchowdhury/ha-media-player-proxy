"""Read image dimensions from a JPEG or PNG header (no Home Assistant imports)."""

# Native art must be portrait and at least this wide.
MIN_WIDTH = 500

_PNG = b"\x89PNG\r\n\x1a\n"
# Start-of-frame markers carry the size. C4, C8 and CC are not frames.
_JPEG_FRAMES = set(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


def image_size(data: bytes) -> tuple[int, int] | None:
    """Return (width, height), or None if it cannot be read."""
    if data.startswith(_PNG) and data[12:16] == b"IHDR" and len(data) >= 24:
        return int.from_bytes(data[16:20]), int.from_bytes(data[20:24])
    if not data.startswith(b"\xff\xd8"):
        return None
    position = 2
    while position + 4 <= len(data):
        if data[position] != 0xFF:
            return None
        marker = data[position + 1]
        if marker == 0xFF:  # Fill byte.
            position += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD8:  # No length field.
            position += 2
            continue
        if marker in _JPEG_FRAMES:
            if position + 9 > len(data):
                return None
            height = int.from_bytes(data[position + 5 : position + 7])
            width = int.from_bytes(data[position + 7 : position + 9])
            return width, height
        position += 2 + int.from_bytes(data[position + 2 : position + 4])
    return None


def passes_gate(size: tuple[int, int] | None) -> bool:
    """Return whether art of this size is good enough to show."""
    if size is None:
        return False
    width, height = size
    return height > width >= MIN_WIDTH
