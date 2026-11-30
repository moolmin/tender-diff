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
    image: bool = False,
    image_box: tuple[int, int, int, int] = (15, 15, 30, 30),
    text: str | None = None,
    page_texts: tuple[str | None, ...] | None = None,
    page_image_boxes: tuple[tuple[int, int, int, int] | None, ...] | None = None,
    media_box: tuple[int, int, int, int] = (0, 0, 612, 792),
    crop_box: tuple[int, int, int, int] | None = None,
    rotation: int = 0,
    text_matrix: tuple[int, int, int, int, int, int] = (1, 0, 0, 1, 72, 720),
    ruled_table: bool = False,
    tables_per_page: int = 1,
    borderless_table: bool = False,
    empty_table_cell: bool = False,
    irregular_table: bool = False,
    multiline_cell: bool = False,
    user_unit: str | None = None,
) -> bytes:
    objects: dict[int, bytes] = {}
    page_ids = list(range(3, page_count + 3))
    content_ids = list(range(page_count + 3, 2 * page_count + 3))
    has_image = image_only or image or page_image_boxes is not None
    image_id = 2 * page_count + 3 if has_image else None
    font_id = (
        2 * page_count + 3 + int(has_image)
        if text is not None or page_texts is not None or ruled_table or borderless_table
        else None
    )
    encryption_id = 2 * page_count + 3 + int(has_image) + int(font_id is not None)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode()
    for page_index, (page_id, content_id) in enumerate(zip(page_ids, content_ids, strict=True)):
        resource_entries = []
        if image_id is not None:
            resource_entries.append(f"/XObject << /Im0 {image_id} 0 R >>")
        if font_id is not None:
            resource_entries.append(f"/Font << /F1 {font_id} 0 R >>")
        resources = f"/Resources << {' '.join(resource_entries)} >>"
        media = " ".join(map(str, media_box))
        crop = f"/CropBox [{' '.join(map(str, crop_box))}] " if crop_box else ""
        unit = f"/UserUnit {user_unit} " if user_unit is not None else ""
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [{media}] {crop}{unit}"
            f"/Rotate {rotation} {resources} /Contents {content_id} 0 R >>"
        ).encode()
        selected_image_box = (
            page_image_boxes[page_index]
            if page_image_boxes is not None
            else (0, 0, 600, 700)
            if image_only
            else image_box
            if image
            else None
        )
        content = b""
        if selected_image_box is not None:
            x, y, width, height = selected_image_box
            content += f"q {width} 0 0 {height} {x} {y} cm /Im0 Do Q ".encode()
        page_text = page_texts[page_index] if page_texts is not None else text
        if image_only and page_texts is None:
            page_text = None
        if ruled_table or borderless_table:
            for table_index in range(tables_per_page):
                offset = table_index * 160
                y_top = 600 - offset
                row_lines = [y_top - 30 * i for i in range(4)]
                y_mid, y_bottom = row_lines[1], row_lines[-1]
                if not borderless_table:
                    for y in row_lines:
                        content += f"72 {y} m 300 {y} l S ".encode()
                    if irregular_table:
                        content += (
                            f"72 {y_top} m 72 {y_bottom} l S "
                            f"180 {y_top} m 180 {y_mid} l S "
                            f"300 {y_top} m 300 {y_bottom} l S "
                        ).encode()
                    else:
                        content += (
                            f"72 {y_top} m 72 {y_bottom} l S "
                            f"180 {y_top} m 180 {y_bottom} l S "
                            f"300 {y_top} m 300 {y_bottom} l S "
                        ).encode()
                label = (f"Criterion{table_index}" if tables_per_page > 1 else "Criterion").encode()
                score = b"Score"
                detail = b"Quality"
                value = b"30"
                content += b"BT /F1 12 Tf "
                content += b"1 0 0 1 80 " + str(y_top - 20).encode() + b" Tm (" + label + b") Tj "
                content += b"1 0 0 1 190 " + str(y_top - 20).encode() + b" Tm (" + score + b") Tj "
                if not multiline_cell:
                    content += (
                        b"1 0 0 1 80 " + str(y_mid - 20).encode() + b" Tm (" + detail + b") Tj "
                    )
                if not empty_table_cell and not multiline_cell:
                    content += (
                        b"1 0 0 1 190 " + str(y_mid - 20).encode() + b" Tm (" + value + b") Tj "
                    )
                content += b"ET "
                if multiline_cell:
                    content += (
                        b"BT /F1 12 Tf 1 0 0 1 80 "
                        + str(y_mid - 10).encode()
                        + b" Tm (Line one) Tj 1 0 0 1 80 "
                        + str(y_mid - 25).encode()
                        + b" Tm (Line two) Tj ET "
                    )
        if page_text is not None or ruled_table or borderless_table:
            encoded = (
                (page_text or "")
                .encode("cp1252")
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
