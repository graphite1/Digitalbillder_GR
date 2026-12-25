"""Bounded, read-only snapshots of the DigitalBuilderGR invoice ledger."""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from typing import Iterator

from invoice_manager.utils.date_utils import billing_month_from_invoice_date, parse_invoice_date
from invoice_manager.utils.money_utils import TAX_RATE_LABELS, tax_included_amount


class ReadError(Exception):
    """Only these fixed messages may cross the MCP boundary."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# Do not call init_db, get_connection, or the archive synchronizer. They may
# create or migrate a DB just by opening it. Exclude contacts and settings.
_ALLOWED = {
    "sqlite_master", "projects", "vendors", "invoices", "invoice_files",
    "invoice_allocations", "work_type_codes", "historical_archived_invoices",
    "historical_archived_allocations",
}


def _authorize(action, table, column, database, origin):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if (action == sqlite3.SQLITE_READ and database == "main"
            and table in _ALLOWED and origin is None):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


@contextmanager
def reader(data_dir: Path) -> Iterator[sqlite3.Connection]:
    """Open only the configured database, in a fresh read transaction."""
    db_file = data_dir / "app.db"
    if not db_file.is_file() or db_file.is_symlink() or db_file.resolve() != db_file:
        raise ReadError("DB_UNAVAILABLE", "指定した保存先にDigitalBuilderGRの台帳がありません。")
    # A WAL reader can create sidecar files if they are absent. The app normally
    # uses rollback journals. Do not create a missing shared-memory index.
    with db_file.open("rb") as stream:
        wal = stream.read(20)[18:20] == b"\x02\x02"
    if wal and not all(Path(str(db_file) + ext).is_file() for ext in ("-wal", "-shm")):
        raise ReadError("DB_BUSY", "台帳の読み取り準備が整っていません。アプリを開いて再確認してください。")
    uri = db_file.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=2, isolation_level=None)) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA temp_store=MEMORY")
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        con.set_authorizer(_authorize)
        yield con


def _parsed_date(value: str) -> str:
    try:
        return parse_invoice_date(value)
    except ValueError:
        return ""


def _tax_ok(line: dict) -> bool:
    net, gross, tax = line["net_yen"], line["gross_yen"], line["tax_yen"]
    rate = line["tax_rate"]
    if rate not in TAX_RATE_LABELS or any(type(n) is not int for n in (net, tax, gross)):
        return False
    if net + tax != gross or (rate == "exempt" and tax):
        return False
    delta = gross - tax_included_amount(net, rate)
    if "rounding_yen" not in line:
        # The archive supplies the tax amount but has no adjustment column.
        return abs(delta) <= 1
    adjustment = line["rounding_yen"]
    return (type(adjustment) is int and adjustment in (-1, 0, 1)
            and delta == adjustment and net > 0 and tax >= 0)


@dataclass
class Invoice:
    external_id: str
    project_code: str
    project_name: str
    vendor: str
    invoice_date: str
    billing_month: str
    gross: int
    net: int | None
    source: str
    visible: bool
    overridden: bool = False
    memo: str = ""
    lines: list[dict] = field(default_factory=list)
    files: list[dict] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    similar_ids: list[str] = field(default_factory=list)
    local_comparison: dict | None = None
    conflicting_project: str | None = None
    document_check: str = "not_checked"

    @property
    def status(self) -> str:
        if not self.flags:
            return "matched"
        if self.flags == ["unallocated"]:
            return "unallocated"
        return "review"

    def check(self) -> None:
        if not self.invoice_date:
            self.flags.append("invalid_invoice_date")
        if not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", self.billing_month):
            self.flags.append("missing_month")
        if self.net is None:
            self.flags.append("missing_net")
        if not self.lines:
            self.flags.append("unallocated")
        elif any(line["net_yen"] is None for line in self.lines):
            self.flags.append("missing_line_amount")
        elif self.net is not None and sum(line["net_yen"] for line in self.lines) != self.net:
            self.flags.append("net_mismatch")
        if self.lines and sum(line["gross_yen"] for line in self.lines) != self.gross:
            self.flags.append("gross_mismatch")
        if any(not line["code"] or not line["valid_code"] for line in self.lines):
            self.flags.append("unknown_code")
        if any(not _tax_ok(line) for line in self.lines):
            self.flags.append("tax_mismatch")


@dataclass
class Snapshot:
    invoices: dict[str, Invoice]
    local_count: int
    archived_count: int
    overlap_count: int
    has_history: bool
    active_codes: dict[str, list[dict]]
    revision: str


def _local(con: sqlite3.Connection) -> dict[str, Invoice]:
    invoices = {}
    by_pk = {}
    for row in con.execute("""
        SELECT i.id, i.external_id, p.project_code, p.project_name, p.is_visible,
               v.vendor_name, i.invoice_date, i.billing_month, i.billing_month_manual_override,
               i.total_amount, i.total_amount_excluded, i.local_memo
          FROM invoices i LEFT JOIN projects p ON p.id = i.project_id
          LEFT JOIN vendors v ON v.id = i.vendor_id ORDER BY i.id
    """):
        if not row["project_code"] or not row["vendor_name"] or not row["external_id"]:
            raise ReadError("INCOMPLETE_INVOICE", "工事、業者、請求書IDの参照先が不足しています。")
        inv = Invoice(row["external_id"], row["project_code"], row["project_name"],
                      row["vendor_name"], _parsed_date(row["invoice_date"]),
                      row["billing_month"], row["total_amount"], row["total_amount_excluded"],
                      "local", bool(row["is_visible"]), bool(row["billing_month_manual_override"]),
                      row["local_memo"] or "")
        by_pk[row["id"]] = inv
        invoices[inv.external_id] = inv
    for r in con.execute("""
        SELECT a.invoice_id, a.id, w.code, w.name, w.is_active, w.project_id AS code_project,
               i.project_id, a.amount, a.amount_excluded, a.tax_rate,
               a.tax_rounding_adjustment, a.memo
          FROM invoice_allocations a JOIN invoices i ON i.id = a.invoice_id
          LEFT JOIN work_type_codes w ON w.id = a.work_type_code_id
          ORDER BY a.invoice_id, a.sort_order, a.id
    """):
        inv = by_pk[r["invoice_id"]]
        net, gross = r["amount_excluded"], r["amount"]
        inv.lines.append(dict(line_no=len(inv.lines) + 1, allocation_id=r["id"],
                              code=r["code"], name=r["name"], net_yen=net, gross_yen=gross,
                              tax_yen=gross - net if net is not None else None,
                              tax_rate=r["tax_rate"], rounding_yen=r["tax_rounding_adjustment"],
                              valid_code=r["is_active"] == 1 and r["code_project"] == r["project_id"],
                              memo=r["memo"] or ""))
    for r in con.execute("""
        SELECT invoice_id, id, file_hash, file_size FROM invoice_files
        WHERE file_type='PDF' ORDER BY invoice_id, id
    """):
        by_pk[r["invoice_id"]].files.append(dict(attachment_id=r["id"], sha256=r["file_hash"],
                                                   bytes=r["file_size"]))
    return invoices


def _archive(con: sqlite3.Connection) -> dict[str, Invoice]:
    archived = {}
    by_pk = {}
    for r in con.execute("""
        SELECT h.id, h.external_id, h.project_code, h.project_name, h.vendor_name,
               h.invoice_date, h.gross_invoice_total, p.is_visible
          FROM historical_archived_invoices h
          LEFT JOIN projects p ON p.project_code=h.project_code
         WHERE h.source='digital_billder' AND h.status='archived' AND h.is_active=1
         ORDER BY h.id
    """):
        day = _parsed_date(r["invoice_date"])
        inv = Invoice(r["external_id"], r["project_code"], r["project_name"], r["vendor_name"],
                      day, billing_month_from_invoice_date(day), r["gross_invoice_total"],
                      None, "archived", r["is_visible"] != 0)
        if inv.external_id in archived:
            raise ReadError("INCONSISTENT_HISTORY", "保管済みの請求書IDが重複しています。")
        archived[inv.external_id] = by_pk[r["id"]] = inv
    for r in con.execute("""
        SELECT historical_invoice_id, line_number, work_type_code, work_type_name,
               net_amount, tax_rate, tax_amount, gross_amount
          FROM historical_archived_allocations
         ORDER BY historical_invoice_id, line_number
    """):
        inv = by_pk.get(r["historical_invoice_id"])
        if inv is not None:
            inv.lines.append(dict(line_no=r["line_number"], code=r["work_type_code"],
                                  name=r["work_type_name"], net_yen=r["net_amount"],
                                  gross_yen=r["gross_amount"], tax_yen=r["tax_amount"],
                                  tax_rate=r["tax_rate"], valid_code=True))
    for inv in archived.values():
        if inv.lines and all(r["net_yen"] is not None for r in inv.lines):
            inv.net = sum(r["net_yen"] for r in inv.lines)
    return archived


def _compare_local(own: Invoice, archived: Invoice) -> dict:
    # An empty local copy is common after an archive refresh. Its default
    # tax-exclusive amount can also differ. Never add it to the archive.
    def signature(i):
        return Counter((line["code"] or "", line["tax_rate"], line["net_yen"], line["gross_yen"])
                       for line in i.lines)

    own.check()
    differences = []
    if own.billing_month != archived.billing_month:
        differences.append("month")
    if own.net != archived.net:
        differences.append("net")
    if own.lines and (own.flags or signature(own) != signature(archived)):
        differences.append("allocations")
    return dict(status=own.status, billing_month=own.billing_month, manual_billing_month=own.overridden,
                net_yen=own.net, allocation_count=len(own.lines), differences=differences,
                work_codes=sorted({line["code"] for line in own.lines if line["code"]}))


def snapshot(con: sqlite3.Connection) -> Snapshot:
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    expected = {"historical_archived_invoices", "historical_archived_allocations"}
    if expected & tables and not expected <= tables:
        raise ReadError("INCOMPLETE_HISTORY", "保管履歴のテーブルが不足しています。")
    local = _local(con)
    history = _archive(con) if expected <= tables else {}
    common = local.keys() & history.keys()
    for key in common:
        own, main = local[key], history[key]
        if (own.project_code, own.vendor, own.invoice_date, own.gross) != (
                main.project_code, main.vendor, main.invoice_date, main.gross):
            main.flags.append("source_conflict")
            if own.project_code != main.project_code:
                main.conflicting_project = own.project_code
        else:
            main.files, main.memo = own.files, own.memo
            main.local_comparison = _compare_local(own, main)
    # The scope is selected AFTER resolving every ID. Never count a local
    # copy again just because a month or project filter hid its archive.
    invoices = {**local, **history}
    candidates = defaultdict(list)
    for inv in invoices.values():
        inv.check()
        candidates[inv.project_code, inv.vendor, inv.invoice_date, inv.gross].append(inv)
    for peers in candidates.values():
        if len(peers) > 1:
            for inv in peers:
                inv.flags.append("possible_duplicate")
                inv.similar_ids = [rec.external_id for rec in peers if rec is not inv]
    active_codes = defaultdict(list)
    for r in con.execute("""
        SELECT p.project_code, w.code, w.name
          FROM work_type_codes w JOIN projects p ON p.id = w.project_id
         WHERE w.is_active = 1 ORDER BY p.project_code, w.sort_order, w.code
    """):
        active_codes[r["project_code"]].append(dict(code=r["code"], name=r["name"]))
    digest = hashlib.sha256()
    digest.update(json.dumps(active_codes, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    for inv in sorted(invoices.values(), key=lambda v: v.external_id):
        digest.update(json.dumps(vars(inv), ensure_ascii=False, sort_keys=True).encode("utf-8"))
    return Snapshot(invoices, len(local), len(history), len(common), bool(expected <= tables),
                    dict(active_codes), digest.hexdigest())
