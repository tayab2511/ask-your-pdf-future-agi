from dataclasses import dataclass
from inspect import signature
import os
from pathlib import Path
from threading import Lock

import pymupdf

from src.core.config import MAX_PAGES, ROOT

PDF_LOCK = Lock()
LINE_TABLE_OPTIONS = ({"use_layout": False} if
                      "use_layout" in signature(pymupdf.table.find_tables).parameters else {})


class InvalidPdf(ValueError):
    pass


@dataclass(frozen=True)
class Chunk:
    page: int
    text: str
    section: str = ""
    kind: str = "text"
    table_id: str = ""


def extract_chunks(data: bytes, chunk_size: int, *, issues=None, max_pages=MAX_PAGES, max_ocr=None) -> tuple[int, list[Chunk]]:
    issues = [] if issues is None else issues
    with PDF_LOCK:
        return _extract(data, chunk_size, issues, max_pages, None if max_ocr is None else [max_ocr])


def _extract(data, chunk_size, issues, max_pages, ocr_budget):
    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass and not pdf.authenticate(""):
                raise InvalidPdf("Unlock the PDF before uploading it.")
            page_count = len(pdf)
            if page_count > max_pages:
                raise InvalidPdf(f"Upload a PDF with at most {max_pages} pages.")
            bookmarks = {page: title for _, title, page in reversed(pdf.get_toc()) if page > 0}
            current_section = ""
            chunks = []
            for number, page in enumerate(pdf, 1):
                native = page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES, sort=True)
                heading = next((
                    span["text"].strip() for block in native["blocks"] for line in block.get("lines", [])
                    for span in line["spans"] if span["size"] >= 16 and 3 <= len(span["text"].strip()) <= 100
                ), "")
                current_section = bookmarks.get(number, heading if not bookmarks and heading else current_section)
                section = current_section or f"Page {number}"
                blocks = _page_blocks(page, native, number, issues, ocr_budget)
                for kind, value in blocks:
                    if kind.startswith("table:"):
                        chunks.append(Chunk(number, value, section, "table", kind))
                    else:
                        chunks.extend(Chunk(number, text, section, kind) for text in split_text(value, chunk_size))
    except InvalidPdf:
        raise
    except (RuntimeError, ValueError, TypeError, IndexError, RecursionError) as error:
        raise InvalidPdf("This file could not be read as a PDF.") from error
    if not chunks:
        raise InvalidPdf("No searchable text was extracted. Check the OCR language data and PDF quality.")
    return page_count, chunks


def _page_blocks(page, native, number, issues, ocr_budget=None):
    tables = []
    grid = []
    drawings = page.get_drawings()
    try:
        # The default line strategy requires drawing paths. Avoid a table scan on prose pages.
        options = LINE_TABLE_OPTIONS if ocr_budget is not None else {}
        finder = page.find_tables(**options) if drawings else None
        if drawings and finder is None:
            issues.append({"page": number, "reason": "table_detection_failed"})
        detected = finder.tables if finder else []
        for table_number, table in enumerate(detected, 1):
            rows = table.extract()
            if len(rows) < 2:
                continue
            grid.append(pymupdf.Rect(table.bbox))
            columns = [i for i in range(len(rows[0])) if any(
                i < len(row) and _cell(row[i]) for row in rows
            )]
            heading = {i: _cell(rows[0][i]) or f"Column {i + 1}" for i in columns}
            for row in rows[1:]:
                if any(_cell(cell) for cell in row):
                    tables.append((f"table:{number}:{table_number}", " | ".join(
                        f"{heading[i]}: {_cell(row[i]) if i < len(row) else ''}" for i in columns
                    )))
    except (ValueError, RuntimeError):
        issues.append({"page": number, "reason": "table_detection_failed"})
        grid.clear()
        tables.clear()

    located = []
    for block in native["blocks"]:
        for line in block.get("lines", []):
            parts = [span["text"] for span in line["spans"] if not any(
                box.contains(pymupdf.Rect(span["bbox"]).tl + (1, 1))
                and box.intersects(pymupdf.Rect(span["bbox"])) for box in grid
            )]
            if parts:
                located.append((pymupdf.Rect(line["bbox"]), "".join(parts)))
    lines = _reading_order(located, page.rect) if not grid else [text for _, text in located]
    result = [("text", normalize_page("\n".join(lines))), *tables]
    images = page.get_image_info()
    significant_image = any(
        (pymupdf.Rect(image["bbox"]) & page.rect).get_area() >= 0.008 * page.rect.get_area()
        and image["width"] >= 100 and image["height"] >= 25 for image in images
    )
    if significant_image or (not lines and not tables and drawings):
        local_data = ROOT / ".rag-data" / "tessdata"
        tessdata = os.getenv("RAG_TESSDATA") or os.getenv("TESSDATA_PREFIX")
        if not tessdata and local_data.is_dir():
            tessdata = str(local_data)
        try:
            if page.rect.get_area() * (180 / 72) ** 2 > 24_000_000:
                raise ValueError("OCR image exceeds the pixel budget.")
            if ocr_budget is not None:
                if not ocr_budget[0]:
                    issues.append({"page": number, "reason": "ocr_page_limit"})
                    return [(kind, value) for kind, value in result if value]
                ocr_budget[0] -= 1
            textpage = page.get_textpage_ocr(
                language=os.getenv("RAG_OCR_LANGUAGE") or "eng", dpi=180,
                full=not (lines or tables), tessdata=tessdata,
            )
            recognized = [
                "".join(span["text"] for span in line["spans"] if "glyphless" in span["font"].lower())
                for block in page.get_text("dict", textpage=textpage, sort=True)["blocks"]
                for line in block.get("lines", [])
            ]
            if ocr_text := normalize_page("\n".join(recognized)):
                result.append(("ocr", ocr_text))
            else:
                issues.append({"page": number, "reason": "image_text_not_recognized"})
        except (RuntimeError, ValueError, OSError):
            issues.append({"page": number, "reason": "ocr_unavailable_or_failed"})
    result = [(kind, value) for kind, value in result if value]
    if not result:
        issues.append({"page": number, "reason": "no_searchable_text"})
    return result


def _cell(value):
    return " ".join((value or "").split())


def _reading_order(lines, page_box):
    midpoint = page_box.x0 + page_box.width / 2
    gap = page_box.width * 0.025
    left = [(box, text) for box, text in lines if box.x1 < midpoint - gap]
    right = [(box, text) for box, text in lines if box.x0 > midpoint + gap]
    if min(len(left), len(right)) < 3:
        return [text for _, text in lines]
    lo = min(min(box.y0 for box, _ in left), min(box.y0 for box, _ in right))
    hi = max(max(box.y1 for box, _ in left), max(box.y1 for box, _ in right))
    overlap = min(max(box.y1 for box, _ in left), max(box.y1 for box, _ in right)) - max(
        min(box.y0 for box, _ in left), min(box.y0 for box, _ in right))
    middle = [(box, text) for box, text in lines if box.y1 > lo and box.y0 < hi]
    if overlap < 24 or len(middle) != len(left) + len(right):
        return [text for _, text in lines]
    return [text for box, text in lines if box.y1 <= lo] + [
        text for box, text in sorted(left, key=lambda line: line[0].y0)
    ] + [
        text for box, text in sorted(right, key=lambda line: line[0].y0)
    ] + [text for box, text in lines if box.y0 >= hi]


def normalize_page(text: str) -> str:
    # Keep line breaks that carry meaning in lists, tables, and code.
    return "\n".join(line.rstrip() for line in text.splitlines()).strip()


def split_text(text: str, size: int):
    overlap = size // 5
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = text.rfind("\n", start + size * 3 // 4, end)
            if boundary == -1:
                boundary = max(text.rfind(space, start + size * 3 // 4, end) for space in (" ", "\t"))
            if boundary != -1:
                end = boundary
        excerpt = text[start:end].strip()
        if excerpt:
            yield excerpt
        if end == len(text):
            break
        start = end - overlap
        # If the overlap starts inside a word, keep the whole word when possible.
        earlier = max(text.rfind(" ", start - overlap // 2, start),
                      text.rfind("\n", start - overlap // 2, start))
        if earlier >= 0:
            start = earlier + 1
