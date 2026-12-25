"""Read one verified page from a registered DigitalBuilderGR original."""
from __future__ import annotations

import base64
import hashlib
import math
from pathlib import Path
import re
import stat
import unicodedata

from invoice_manager.services.zip_reader import MAX_PDF_SIZE_BYTES
from invoice_manager.utils.file_safety import sanitize_path_part
from .ledger import ReadError
from .queries import get_invoice


def _reject():
    raise ReadError("ATTACHMENT_UNAVAILABLE", "対象の請求に属する保存済み原本を確認できません。")


def checked_pdf(con, data_dir: Path, invoice, attachment_id: int) -> bytes:
    file = next((f for f in invoice.files if f["attachment_id"] == attachment_id), None)
    if not file:
        _reject()
    found = con.execute("""
        SELECT f.stored_file_path FROM invoice_files f
          JOIN invoices i ON i.id = f.invoice_id
         WHERE i.external_id = ? AND f.id = ? AND f.file_type = 'PDF'
    """, (invoice.external_id, attachment_id)).fetchone()
    if not found:
        _reject()
    path = Path(found[0])
    original = data_dir / "originals"
    # Check lexical containment before resolving any path from the ledger.
    # Never follow links to a different invoice, a network share or backup.
    if not path.is_absolute() or not path.is_relative_to(original):
        _reject()
    parts = path.relative_to(original).parts
    if (len(parts) not in (3, 4) or path.suffix.lower() != ".pdf" or
            any(p in (".", "..") or ":" in p or "\\" in p for p in parts)
            or parts[-2] != sanitize_path_part(invoice.external_id, "unknown_id")):
        _reject()
    current = data_dir
    for p in ("originals", *parts):
        current /= p
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            _reject()
    if (not stat.S_ISREG(info.st_mode) or path.resolve(strict=True) != path
            or not 0 < info.st_size == file["bytes"] <= MAX_PDF_SIZE_BYTES):
        _reject()
    with path.open("rb") as stream:
        body = stream.read(info.st_size + 1)
    if len(body) != info.st_size or hashlib.sha256(body).hexdigest() != file["sha256"]:
        raise ReadError("ATTACHMENT_CHANGED", "保存時と原本の内容が異なります。再照合してください。")
    return body


def render(body: bytes, page_number: int, mode: str):
    try:
        import pymupdf as pdf
    except ImportError:
        raise ReadError("PDF_UNAVAILABLE", "PDFを読むにはアプリのPyMuPDFが必要です。") from None
    pdf.TOOLS.mupdf_display_errors(False)
    pdf.TOOLS.mupdf_display_warnings(False)
    try:
        with pdf.open(stream=body, filetype="pdf") as doc:
            if not doc.is_pdf or doc.needs_pass:
                raise ReadError("PDF_LOCKED", "保護されたPDFを開けません。")
            if not 1 <= page_number <= doc.page_count:
                raise ReadError("PAGE_NOT_FOUND", "指定ページはありません。")
            page = doc[page_number - 1]
            meta = dict(page=page_number, page_count=doc.page_count, format=mode)
            if mode == "text":
                text = page.get_text("text", sort=True).strip()
                return dict(meta, text=text[:12000], truncated=len(text) > 12000,
                            image_recommended=not text or len(text) > 12000), None
            side = max(page.rect.width, page.rect.height)
            if not math.isfinite(side) or side <= 0:
                _reject()
            scale = min(3.0, 1800 / side)
            pix = page.get_pixmap(matrix=pdf.Matrix(scale, scale), colorspace=pdf.csRGB,
                                  alpha=False, annots=False)
            raw = pix.tobytes("jpeg", jpg_quality=86)
            if len(raw) > 2_000_000:
                raise ReadError("PAGE_TOO_LARGE", "画像が大きすぎます。文字表示で確認してください。")
            return dict(meta, width=pix.width, height=pix.height), dict(
                type="image", mimeType="image/jpeg", data=base64.b64encode(raw).decode("ascii"))
    except ReadError:
        raise
    except Exception:
        raise ReadError("PDF_UNREADABLE", "このページは読み取れません。") from None


def attached_page(con, data_dir, snapshot, args):
    invoice = get_invoice(snapshot, args)
    try:
        return checked_pdf(con, data_dir, invoice, args["attachment_id"])
    except (OSError, ValueError):
        _reject()


def project_evidence(text: str, project_code: str) -> dict:
    # Restrict automatic comparison to explicitly labelled full numeric codes.
    # Short job numbers, dates, bank numbers and tax IDs must not be inferred.
    normalized = unicodedata.normalize("NFKC", text)
    codes = sorted(set(re.findall(r"工\s*事\s*コ\s*ー\s*ド\s*:?\s*([0-9]{12})(?![0-9A-Za-z_-])",
                                  normalized)))
    if not codes or not re.fullmatch("[0-9]{12}", project_code):
        status = "unverified"
    elif codes == [project_code]:
        status = "same_code"
    else:
        status = "code_conflict"
    return dict(project_check=status, document_project_codes=codes)


def collect_covers(con, data_dir, invoices):
    """Bound the time and memory spent under a DB read transaction."""
    result = {}
    remaining, count = 64 * 1024 * 1024, 160
    for invoice in invoices:
        covers = []
        result[invoice.external_id] = covers
        for index, f in enumerate(invoice.files):
            key = f["attachment_id"]
            if index >= 6 or count <= 0 or not f["bytes"] or not 0 < f["bytes"] <= remaining:
                covers.append((key, None, "CHECK_LIMIT"))
                continue
            remaining -= f["bytes"]
            count -= 1
            try:
                covers.append((key, checked_pdf(con, data_dir, invoice, key), None))
            except ReadError as exc:
                covers.append((key, None, exc.code))
            except (OSError, ValueError):
                covers.append((key, None, "ATTACHMENT_UNAVAILABLE"))
    return result


def cover_checks(covers, project_code):
    """Check first-page labels only. Never disclose full PDF text in a detail call."""
    result = []
    for key, body, error in covers:
        item = dict(attachment_id=key, page=1, project_check="unverified")
        if body:
            try:
                page, _ = render(body, 1, "text")
                item.update(project_evidence(page["text"], project_code))
                item.update(page_count=page["page_count"], image_recommended=page["image_recommended"])
            except ReadError as exc:
                error = exc.code
        if error:
            item.update(error=error)
        result.append(item)
    return result


def check_project(invoice, covers):
    checks = cover_checks(covers, invoice.project_code)
    results = {item["project_check"] for item in checks}
    failures = {item["error"] for item in checks if "error" in item}
    if "code_conflict" in results:
        invoice.document_check = "code_conflict"
        invoice.flags.append("document_code_conflict")
    elif failures - {"CHECK_LIMIT", "PDF_UNAVAILABLE", "PDF_LOCKED", "PDF_UNREADABLE"}:
        invoice.document_check = "unavailable"
        invoice.flags.append("attachment_unavailable")
    elif not checks:
        invoice.document_check = "no_attachment"
    elif results == {"same_code"}:
        invoice.document_check = "same_code"
    elif "same_code" in results:
        invoice.document_check = "partial"
    elif "CHECK_LIMIT" in failures:
        invoice.document_check = "check_limit"
    else:
        invoice.document_check = "unverified"
    return checks
