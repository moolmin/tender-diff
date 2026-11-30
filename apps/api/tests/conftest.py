"""Small deterministic PDF fixtures built from the PDF syntax in the standard library."""

import hashlib
import struct
from collections.abc import Callable

import pytest

_PASSWORD_PADDING = bytes.fromhex(
    "28bf4e5e4e758a4164004e56fffaff01082e2e00b6d0683e802f0ca9fe6453697a"
)


def _pad_password(password: str) -> bytes:
    return (password.encode("latin-1") + _PASSWORD_PADDING)[:32]


def _rc4(key: bytes, data: bytes) -> bytes:
    state = list(range(256))
    j = 0
    for i in range(256):
        j = (j + state[i] + key[i % len(key)]) % 256
        state[i], state[j] = state[j], state[i]
    output = bytearray()
    i = j = 0
    for value in data:
        i = (i + 1) % 256
        j = (j + state[i]) % 256
        state[i], state[j] = state[j], state[i]
        output.append(value ^ state[(state[i] + state[j]) % 256])
    return bytes(output)


def make_pdf(
    page_count: int = 1,
    *,
    password: str | None = None,
    image_only: bool = False,
    text: str | None = None,
    media_box: tuple[int, int, int, int] = (0, 0, 612, 792),
    crop_box: tuple[int, int, int, int] | None = None,
    rotation: int = 0,
    text_matrix: tuple[int, int, int, int, int, int] = (1, 0, 0, 1, 72, 720),
) -> bytes:
    objects: dict[int, bytes] = {}
    page_ids = list(range(3, page_count + 3))
    content_ids = list(range(page_count + 3, 2 * page_count + 3))
    image_id = 2 * page_count + 3 if image_only else None
    font_id = 2 * page_count + 3 + int(image_only) if text is not None else None
    encryption_id = 2 * page_count + 3 + int(image_only) + int(font_id is not None)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode()
    for page_id, content_id in zip(page_ids, content_ids, strict=True):
        resource_entries = []
        if image_id is not None:
            resource_entries.append(f"/XObject << /Im0 {image_id} 0 R >>")
        if font_id is not None:
            resource_entries.append(f"/Font << /F1 {font_id} 0 R >>")
        resources = f"/Resources << {' '.join(resource_entries)} >>"
        media = " ".join(map(str, media_box))
        crop = f"/CropBox [{' '.join(map(str, crop_box))}] " if crop_box else ""
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [{media}] {crop}"
            f"/Rotate {rotation} {resources} /Contents {content_id} 0 R >>"
        ).encode()
        content = b"q 100 0 0 100 10 10 cm /Im0 Do Q" if image_only else b""
        if text is not None:
            encoded = (
                text.encode("cp1252")
                .replace(b"\\", b"\\\\")
                .replace(b"(", b"\\(")
                .replace(b")", b"\\)")
            )
            matrix = " ".join(map(str, text_matrix)).encode()
            content += b" BT /F1 12 Tf " + matrix + b" Tm (" + encoded + b") Tj ET"
        objects[content_id] = (
            f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream"
        )
    if image_id is not None:
        pixels = b"\xff\xff\xff"
        objects[image_id] = (
            b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 "
            b"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Length 3 >>\nstream\n"
            + pixels
            + b"\nendstream"
        )
    if font_id is not None:
        objects[font_id] = (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
        )

    document_id = bytes.fromhex("0123456789abcdef0123456789abcdef")
    if password is not None:
        owner_key = hashlib.md5(_pad_password("owner")).digest()[:5]
        owner_entry = _rc4(owner_key, _pad_password(password))
        file_key = hashlib.md5(
            _pad_password(password) + owner_entry + struct.pack("<i", -4) + document_id
        ).digest()[:5]
        user_entry = _rc4(file_key, _PASSWORD_PADDING)
        objects[encryption_id] = (
            b"<< /Filter /Standard /V 1 /R 2 /O <"
            + owner_entry.hex().encode()
            + b"> /U <"
            + user_entry.hex().encode()
            + b"> /P -4 >>"
        )

    data = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {0: 0}
    for object_id in sorted(objects):
        offsets[object_id] = len(data)
        data.extend(f"{object_id} 0 obj\n".encode())
        data.extend(objects[object_id])
        data.extend(b"\nendobj\n")
    xref_offset = len(data)
    maximum_id = max(objects)
    data.extend(f"xref\n0 {maximum_id + 1}\n".encode())
    data.extend(b"0000000000 65535 f \n")
    for object_id in range(1, maximum_id + 1):
        data.extend(f"{offsets[object_id]:010d} 00000 n \n".encode())
    trailer = f"<< /Size {maximum_id + 1} /Root 1 0 R".encode()
    if password is not None:
        hex_id = document_id.hex().encode()
        trailer += (
            b" /Encrypt "
            + str(encryption_id).encode()
            + b" 0 R /ID [<"
            + hex_id
            + b"><"
            + hex_id
            + b">]"
        )
    data.extend(b"trailer\n" + trailer + b">>\n")
    data.extend(f"startxref\n{xref_offset}\n%%EOF\n".encode())
    return bytes(data)


@pytest.fixture
def pdf_factory() -> Callable[..., bytes]:
    return make_pdf
