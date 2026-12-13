import csv
from dataclasses import dataclass, field
import hashlib
import io
import mimetypes
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any
import zipfile

from docx import Document as DocxDocument
import openpyxl
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED_BYTES = 100 * 1024 * 1024

ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pdf",
        ".docx",
        ".doc",
        ".txt",
        ".md",
        ".xlsx",
        ".xls",
        ".csv",
        ".pptx",
        ".ppt",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
    }
)

BLOCKED_MACRO_EXTENSIONS: frozenset[str] = frozenset(
    {".docm", ".xlsm", ".pptm", ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".html", ".htm"}
)


class DocumentValidationError(ValueError):
    """Raised when an uploaded file fails security, format, or size validation."""


@dataclass
class ParsedDocument:
    """Normalized extracted text, structured tables, metadata, and warnings."""

    filename: str
    extension: str
    mime_type: str
    size_bytes: int
    sha256: str
    status: str
    extracted_text: str
    tables: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _inspect_office_zip_safety(content: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            total_uncompressed = 0
            for info in zf.infolist():
                total_uncompressed += info.file_size
                name_lower = info.filename.lower()
                if "vbaproject.bin" in name_lower or name_lower.endswith(".bin") and "vba" in name_lower:
                    raise DocumentValidationError(
                        "Macro-enabled Office files (vbaProject.bin) are blocked for security."
                    )
                if ".." in info.filename or info.filename.startswith(("/", "\\")):
                    raise DocumentValidationError("Unsafe path traversal entry inside document archive.")
            if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise DocumentValidationError("Document archive exceeds safe uncompressed size limit.")
    except zipfile.BadZipFile as exc:
        raise DocumentValidationError("Corrupted or invalid Office archive.") from exc


def validate_upload(
    filename: str,
    content: bytes,
    *,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> tuple[str, str, str]:
    """Validate upload extension, size, magic structure, and macro safety."""
    safe_name = Path(filename or "upload").name.strip()
    if not safe_name:
        raise DocumentValidationError("Filename cannot be empty.")

    ext = Path(safe_name).suffix.lower()
    if ext in BLOCKED_MACRO_EXTENSIONS:
        raise DocumentValidationError(f"File extension '{ext}' is blocked for security.")
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentValidationError(
            f"Unsupported file type '{ext or 'none'}'. Supported: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
        )

    if not content:
        raise DocumentValidationError("Uploaded file is empty.")
    if len(content) > max_bytes:
        raise DocumentValidationError(
            f"File exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB)."
        )

    if ext in (".docx", ".xlsx", ".pptx"):
        _inspect_office_zip_safety(content)

    mime_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
    return safe_name, ext, mime_type


def _decode_text(content: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def _extract_pdf(content: bytes) -> tuple[str, dict[str, Any], list[str]]:
    reader = PdfReader(io.BytesIO(content))
    pages_text: list[str] = []
    empty_pages: list[int] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if txt:
            pages_text.append(f"--- Page {idx} ---\n{txt}")
        else:
            empty_pages.append(idx)

    warnings: list[str] = []
    if empty_pages:
        warnings.append(
            f"PDF pages with no selectable text (OCR needed for scanned content): {empty_pages}"
        )
    status = "parsed" if pages_text else "partial_unreadable"
    return "\n\n".join(pages_text), {"page_count": len(reader.pages), "empty_pages": empty_pages}, warnings


def _extract_docx(content: bytes) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    doc = DocxDocument(io.BytesIO(content))
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    tables: list[dict[str, Any]] = []
    for t_idx, table in enumerate(doc.tables, start=1):
        rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        if rows:
            headers = rows[0]
            data_rows = rows[1:] if len(rows) > 1 else []
            tables.append({"name": f"Table {t_idx}", "headers": headers, "rows": data_rows})
    return "\n\n".join(paragraphs), tables, {"paragraph_count": len(paragraphs), "table_count": len(tables)}


def _extract_xlsx(content: bytes) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    tables: list[dict[str, Any]] = []
    text_sections: list[str] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            all_rows: list[list[Any]] = []
            for row in ws.iter_rows(values_only=True):
                if any(cell is not None and str(cell).strip() != "" for cell in row):
                    all_rows.append(["" if c is None else c for c in row])
            if not all_rows:
                continue
            headers = [str(h).strip() or f"Column_{i+1}" for i, h in enumerate(all_rows[0])]
            data_rows = all_rows[1:]
            tables.append({"name": sheet_name, "headers": headers, "rows": data_rows})
            preview_lines = [" | ".join(headers)]
            for r in data_rows[:30]:
                preview_lines.append(" | ".join(str(v) for v in r))
            text_sections.append(f"--- Sheet: {sheet_name} ({len(data_rows)} rows) ---\n" + "\n".join(preview_lines))
    finally:
        wb.close()
    return "\n\n".join(text_sections), tables, {"sheet_count": len(tables)}


def _extract_csv(content: bytes) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    text = _decode_text(content)
    lines = text.splitlines()
    if not lines:
        return "", [], {"row_count": 0}
    sample = "\n".join(lines[:10])
    try:
        dialect = csv.Sniffer().sniff(sample)
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect=dialect))
    if not rows:
        return "", [], {"row_count": 0}
    headers = [str(h).strip() or f"Column_{i+1}" for i, h in enumerate(rows[0])]
    data_rows = rows[1:]
    table = {"name": "CSV Data", "headers": headers, "rows": data_rows}
    preview = [" | ".join(headers)] + [" | ".join(str(c) for c in r) for r in data_rows[:40]]
    return "\n".join(preview), [table], {"row_count": len(data_rows), "column_count": len(headers)}


def _extract_pptx(content: bytes) -> tuple[str, dict[str, Any]]:
    prs = Presentation(io.BytesIO(content))
    slides_text: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        chunks: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    chunks.append(txt)
            if shape.has_table:
                for row in shape.table.rows:
                    row_txt = " | ".join(c.text.strip() for c in row.cells)
                    if row_txt.strip(" |"):
                        chunks.append(row_txt)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                chunks.append(f"[Speaker Notes] {notes}")
        if chunks:
            slides_text.append(f"--- Slide {idx} ---\n" + "\n".join(chunks))
    return "\n\n".join(slides_text), {"slide_count": len(prs.slides)}


def _extract_image_ocr(content: bytes, ext: str, work_dir: Path | None = None) -> tuple[str, dict[str, Any], list[str]]:
    try:
        with Image.open(io.BytesIO(content)) as img:
            width, height = img.size
            img_format = img.format
    except Exception as exc:
        raise DocumentValidationError(f"Invalid or corrupted image file: {exc}") from exc

    meta = {"width": width, "height": height, "image_format": img_format}
    tesseract_bin = shutil.which("tesseract")
    if not tesseract_bin:
        return (
            "",
            {**meta, "ocr_available": False},
            ["OCR engine (tesseract) is not installed on this host; image metadata preserved without OCR text."],
        )

    scratch_dir = work_dir or (Path(__file__).resolve().parents[3] / "data" / "ocr_tmp")
    scratch_dir.mkdir(parents=True, exist_ok=True)
    tmp_img = scratch_dir / f"ocr_{hashlib.sha256(content).hexdigest()[:12]}{ext}"
    try:
        tmp_img.write_bytes(content)
        proc = subprocess.run(
            [tesseract_bin, str(tmp_img), "stdout"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        extracted = (proc.stdout or "").strip()
        warnings = [] if extracted else ["OCR ran but detected no readable text in image."]
        return extracted, {**meta, "ocr_available": True}, warnings
    finally:
        if tmp_img.exists():
            tmp_img.unlink()


def parse_document(
    filename: str,
    content: bytes,
    *,
    work_dir: Path | None = None,
) -> ParsedDocument:
    """Validate and parse an uploaded document without executing macros or scripts."""
    safe_name, ext, mime_type = validate_upload(filename, content)
    digest = hashlib.sha256(content).hexdigest()
    warnings: list[str] = []
    tables: list[dict[str, Any]] = []
    metadata: dict[str, Any] = {}
    extracted_text = ""
    status = "parsed"

    if ext == ".pdf":
        extracted_text, metadata, pdf_warnings = _extract_pdf(content)
        warnings.extend(pdf_warnings)
        if not extracted_text:
            status = "unreadable_or_scanned"
    elif ext == ".docx":
        extracted_text, tables, metadata = _extract_docx(content)
    elif ext == ".doc":
        raw_ascii = re.findall(rb"[ -~\r\n]{6,}", content)
        extracted_text = "\n".join(chunk.decode("ascii", errors="ignore") for chunk in raw_ascii[:200])
        warnings.append("Legacy binary .doc format has limited extraction; convert to .docx or .pdf for full fidelity.")
        status = "partial_legacy"
    elif ext in (".txt", ".md"):
        extracted_text = _decode_text(content).strip()
        if ext == ".md":
            headings = [line.lstrip("# ").strip() for line in extracted_text.splitlines() if line.lstrip().startswith("#")]
            metadata["headings"] = headings
    elif ext == ".xlsx":
        extracted_text, tables, metadata = _extract_xlsx(content)
    elif ext == ".xls":
        warnings.append("Legacy binary .xls format is not parsed directly; export as .xlsx or .csv for full table extraction.")
        status = "partial_legacy"
    elif ext == ".csv":
        extracted_text, tables, metadata = _extract_csv(content)
    elif ext == ".pptx":
        extracted_text, metadata = _extract_pptx(content)
    elif ext == ".ppt":
        warnings.append("Legacy binary .ppt format is not parsed directly; export as .pptx or .pdf for full slide extraction.")
        status = "partial_legacy"
    elif ext in (".png", ".jpg", ".jpeg", ".webp"):
        extracted_text, metadata, ocr_warnings = _extract_image_ocr(content, ext, work_dir=work_dir)
        warnings.extend(ocr_warnings)
        if not extracted_text:
            status = "ocr_unavailable" if not metadata.get("ocr_available") else "no_text_detected"

    return ParsedDocument(
        filename=safe_name,
        extension=ext,
        mime_type=mime_type,
        size_bytes=len(content),
        sha256=digest,
        status=status,
        extracted_text=extracted_text,
        tables=tables,
        metadata=metadata,
        warnings=warnings,
    )
