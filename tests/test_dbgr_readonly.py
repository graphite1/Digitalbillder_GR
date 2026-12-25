"""Read-only MCP tests with synthetic SQLite invoices and PDFs."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from invoice_manager import db
from invoice_manager.services.historical_costs import _SCHEMA_STATEMENTS
from tools import digitalbuilder_mcp as mcp


class InvoiceReadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dbgr-invoice-")
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name).resolve()
        self.file = self.data / "app.db"
        self.con = sqlite3.connect(self.file, isolation_level=None)
        self.addCleanup(self.con.close)
        self.con.executescript(db.SCHEMA)
        self.con.executescript("""
            INSERT INTO projects VALUES (1,'0001','架空工事',1,'',''),(2,'0020','非表示',0,'','');
            INSERT INTO vendors VALUES (1,'Ａ建設','',''),(2,'別業者','','');
            INSERT INTO work_type_codes(id,project_id,code,name,is_active,created_at,updated_at)
              VALUES (1,1,'005','架空費',1,'',''), (2,2,'005','別工事',1,'',''),
                     (3,1,'006','無効',0,'',''), (4,NULL,'007','工事なし',1,'','');
        """)

    def invoice(self, key="inv", day="2026-12-10", month="2027-01", *,
                project=1, vendor=1, net=100, gross=110, manual=False):
        return self.con.execute("""
            INSERT INTO invoices(external_id,project_id,vendor_id,invoice_date,billing_month,
              billing_month_manual_override,total_amount,total_amount_excluded,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,'','')
        """, (key, project, vendor, day, month, manual, gross, net)).lastrowid

    def allocation(self, pk, *, code_id=1, net=100, gross=110, rate="10", adjust=0):
        self.con.execute("""
            INSERT INTO invoice_allocations(invoice_id,work_type_code_id,amount,amount_excluded,
              tax_rate,tax_rounding_adjustment,created_at,updated_at) VALUES (?,?,?,?,?,?,'','')
        """, (pk, code_id, gross, net, rate, adjust))

    def archive(self, key="inv", *, day="2026-12-10", gross=110, active=True, code="005"):
        for sql in _SCHEMA_STATEMENTS:
            self.con.execute(sql)
        pk = self.con.execute("""
            INSERT INTO historical_archived_invoices(external_id,project_code,project_name,vendor_name,
                invoice_date,gross_invoice_total,status,is_active,fetched_at,updated_at)
            VALUES (?,'0001','架空工事','Ａ建設',?,?,'archived',?,'','')
        """, (key, day, gross, active)).lastrowid
        self.con.execute("""
            INSERT INTO historical_archived_allocations(historical_invoice_id,line_number,work_type_code,
                work_type_name,net_amount,tax_rate,tax_amount,gross_amount)
            VALUES (?,1,?,'架空費',100,'10',?,?)
        """, (pk, code, gross-100, gross))

    def call(self, tool="list_invoices", **args):
        result = mcp.tool_result(self.data, "dbgr_" + tool, args)
        self.assertFalse(result["isError"], result["structuredContent"])
        self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        return result["structuredContent"]["data"]

    def fails(self, expected, tool="list_invoices", **args):
        result = mcp.tool_result(self.data, "dbgr_" + tool, args)
        self.assertTrue(result["isError"])
        self.assertEqual(expected, result["structuredContent"]["error"]["code"])
        self.assertNotIn(str(self.data), str(result))

    def test_distinct_months_hidden_projects_and_manual_overrides(self):
        self.invoice()
        self.invoice("earlier", "2026-12-09", "2026-12")
        self.invoice("manual", "2026-12-31", "2026-12", manual=True)
        self.invoice("hidden", project=2)
        dec = self.call(month="2026-12", vendor="a建設")
        self.assertEqual(["manual", "earlier"], [x["external_id"] for x in dec["items"]])
        self.assertTrue(dec["items"][0]["manual_billing_month"])
        self.assertEqual({"2027-01": 1}, dec["scope"]["other_periods"])
        self.assertEqual(1, dec["scope"]["hidden_excluded"])
        self.assertEqual(3, self.call(month="2026-12", basis="invoice_date")["total_count"])
        self.assertEqual(4, self.call(month="all", include_hidden=True)["total_count"])
        self.fails("PROJECT_NOT_FOUND", month="all", project_code="1")
        self.fails("NOT_FOUND", "invoice_detail", external_id="inv", project_code="0020")

    def test_archived_authority_and_local_month_difference(self):
        self.invoice(month="2026-12", manual=True, net=99)
        self.archive()
        self.archive("gone", active=False)
        self.assertEqual(0, self.call(month="2026-12")["total_count"])
        result = self.call("review_month", month="2027-01")
        self.assertEqual(1, result["saved"]["overlap"])
        self.assertEqual(1, result["saved"]["distinct"])
        self.assertEqual(100, result["current"]["matched_net_yen"])
        self.assertEqual({"month": 1, "net": 1}, result["current"]["local_differences"])
        inv = self.call("invoice_detail", external_id="inv")["invoice"]
        self.assertEqual("archived", inv["source"])
        self.assertEqual("unallocated", inv["local_comparison"]["status"])
        self.assertTrue(inv["local_comparison"]["manual_billing_month"])
        self.assertEqual("2026-12", inv["local_comparison"]["billing_month"])

    def test_archived_different_allocation_and_conflicting_identity(self):
        self.allocation(self.invoice())
        self.archive(code="009")
        result = self.call("invoice_detail", external_id="inv")["invoice"]
        self.assertEqual(["allocations"], result["local_comparison"]["differences"])
        self.assertEqual(["009"], result["work_codes"])
        self.con.execute("UPDATE invoices SET vendor_id=2, local_memo='other'")
        detail = self.call("invoice_detail", external_id="inv")
        self.assertIn("source_conflict", detail["invoice"]["issues"])
        self.assertIsNone(detail["invoice"]["local_comparison"])
        self.assertFalse(detail["memo"])
        self.assertEqual([], detail["attachments"])
        self.assertIsNone(self.call("review_month", month="2027-01")["current"]["matched_net_yen"])

    def test_conflicting_projects_never_silently_hide_an_invoice(self):
        self.invoice(project=2)
        self.archive()
        for code in ("0001", "0020"):
            self.fails("PROJECT_CONFLICT", "review_month", month="2027-01", project_code=code)
            self.fails("PROJECT_CONFLICT", month="all", project_code=code)
        held = self.call(month="all", status="review", include_hidden=True)["items"]
        self.assertEqual(1, len(held))
        self.assertEqual("0020", held[0]["conflicting_project"])
        self.assertIn("source_conflict", held[0]["issues"])

    def test_archived_overlap_with_missing_local_amount(self):
        pk = self.invoice()
        self.allocation(pk, net=None, gross=44)
        self.allocation(pk, net=60, gross=66)
        self.archive()
        result = self.call("review_month", month="2027-01")
        self.assertEqual(100, result["current"]["matched_net_yen"])
        self.assertEqual({"allocations": 1}, result["current"]["local_differences"])

    def test_multi_month_and_code_sum_use_only_matched_invoices(self):
        self.archive(day="2026-12-09")
        pk = self.invoice("second")
        self.allocation(pk, net=60, gross=66)
        self.allocation(pk, net=40, gross=44)
        self.invoice("pending", "2026-12-11")
        self.invoice("later", "2027-01-10", "2027-02")
        result = self.call("review_month", month="2027-01", project_code="0001")["items"][0]
        self.assertEqual(100, result["current"]["unallocated_net_yen"])
        self.assertEqual(200, result["through_month"]["matched_net_yen"])
        self.assertEqual(3, result["through_month"]["invoice_count"])
        self.assertEqual(["2026-12", "2027-01"], [m["month"] for m in result["monthly_history"]])
        code = result["by_code"][0]
        self.assertEqual(("005", 1, 100, 200), (code["work_code"], code["month_count"],
                         code["month_matched_net_yen"], code["cumulative_matched_net_yen"]))
        quiet = self.call("review_month", month="2027-03", project_code="0001")["items"][0]
        self.assertIsNone(quiet["by_code"][0]["month_matched_net_yen"])
        self.assertEqual(200, quiet["by_code"][0]["cumulative_matched_net_yen"])

    def test_same_date_vendor_amount_different_ids_are_held(self):
        self.allocation(self.invoice("a"))
        self.allocation(self.invoice("b"))
        data = self.call(month="all", status="pending")
        totals = data["summary_before_status_filter"]
        self.assertEqual(2, totals["review_count"])
        self.assertIsNone(totals["pending_net_yen"])
        self.assertIsNone(totals["matched_net_yen"])
        detail = self.call("invoice_detail", external_id="a")
        self.assertEqual(["b"], detail["possible_duplicates"])

    def test_null_zero_mismatch_and_incomplete_metadata(self):
        self.invoice("zero", net=0, gross=0)
        self.invoice("missing", net=None, gross=1)
        self.allocation(self.invoice("bad", net=300, gross=330))
        self.invoice("bad-date", day="unknown", month="")
        data = {x["external_id"]: x for x in self.call(month="all")["items"]}
        self.assertIsNone(data["missing"]["net_yen"])
        self.assertIn("missing_net", data["missing"]["issues"])
        self.assertEqual(0, data["zero"]["net_yen"])
        self.assertEqual("unallocated", data["zero"]["status"])
        self.assertEqual(["net_mismatch", "gross_mismatch"], data["bad"]["issues"])
        self.assertIn("invalid_invoice_date", data["bad-date"]["issues"])
        self.assertIn("missing_month", data["bad-date"]["issues"])

    def test_tax_and_code_validation(self):
        self.allocation(self.invoice())
        for gross, rate, adjust, code, expected in [
            (111, "10", 1, None, "matched"), (109, "10", -1, None, "matched"),
            (108, "8", 0, None, "matched"), (100, "exempt", 0, None, "matched"),
            (110, "8", 0, None, "tax_mismatch"), (112, "10", 2, None, "tax_mismatch"),
            (101, "exempt", 1, None, "tax_mismatch"), (110, "10", 0, 2, "unknown_code"),
            (110, "10", 0, 3, "unknown_code"), (110, "10", 0, 4, "unknown_code"),
        ]:
            with self.subTest(gross=gross, rate=rate, adjust=adjust, code=code):
                self.con.execute("UPDATE invoices SET total_amount=?", (gross,))
                self.con.execute("""UPDATE invoice_allocations SET amount=?, tax_rate=?,
                                    tax_rounding_adjustment=?, work_type_code_id=?""",
                                 (gross, rate, adjust, code or 1))
                row = self.call(month="all")["items"][0]
                if expected == "matched":
                    self.assertEqual("matched", row["status"])
                else:
                    self.assertIn(expected, row["issues"])
                    self.assertEqual("review", row["status"])

    def test_archived_tax_and_partial_schema(self):
        self.archive("rounding", gross=111)
        self.archive("mismatch", gross=140)
        rows = {x["external_id"]: x for x in self.call(month="all")["items"]}
        self.assertEqual("matched", rows["rounding"]["status"])
        self.assertIn("tax_mismatch", rows["mismatch"]["issues"])
        self.con.execute("ALTER TABLE historical_archived_allocations RENAME TO saved_lines")
        self.fails("INCOMPLETE_HISTORY")

    def test_candidates_need_prior_date_and_same_vendor_and_project(self):
        self.invoice()
        self.archive("old", day="2026-11-10")
        self.archive("future", day="2027-01-19", code="009")
        self.allocation(self.invoice("other", "2026-11-10", vendor=2))
        self.allocation(self.invoice("hidden", "2026-11-10", project=2), code_id=2)
        detail = self.call("invoice_detail", external_id="inv")
        self.assertEqual([dict(code="005", active_for_project=True, invoice_count=1, example_ids=["old"])],
                         detail["historical_candidates"])
        self.assertEqual([], detail["allocation_lines"]["items"])
        self.assertEqual([dict(code="005", name="架空費")], detail["project_work_codes"])
        self.con.execute("UPDATE work_type_codes SET is_active=0 WHERE id=1")
        detail = self.call("invoice_detail", external_id="inv")
        self.assertEqual([], detail["project_work_codes"])
        self.assertFalse(detail["historical_candidates"][0]["active_for_project"])

    def test_revision_and_paged_results(self):
        self.invoice()
        self.invoice("new", "2026-12-18")
        first, _ = mcp.invoke(self.data, "dbgr_list_invoices", dict(month="all", limit=1))
        self.assertEqual(1, first["data"]["next_offset"])
        self.fails("REVISION_REQUIRED", month="all", offset=1)
        args = dict(month="all", offset=1, revision=first["revision"])
        self.assertEqual("inv", self.call(**args)["items"][0]["external_id"])
        self.con.execute("UPDATE invoices SET total_amount=120 WHERE external_id='new'")
        self.fails("STALE_DATA", **args)

    def test_readonly_restricted_connection_and_input(self):
        self.invoice()
        before = self.file.read_bytes()
        with mcp.reader(self.data) as con:
            for sql in ("SELECT * FROM vendor_contacts", "UPDATE invoices SET total_amount=2",
                        "ATTACH DATABASE ':memory:' AS other", "PRAGMA query_only=OFF"):
                with self.subTest(sql=sql), self.assertRaises(sqlite3.DatabaseError):
                    con.execute(sql)
        for args in ({"path": "other"}, {"month": "all\n"}, {"limit": True},
                     {"include_hidden": 1}, {"revision": "abc"}, {"sql": "SELECT 1"}):
            self.fails("INVALID_INPUT", **args)
        self.call(month="all")
        self.assertEqual(before, self.file.read_bytes())
        self.assertEqual([self.file], list(self.data.iterdir()))

    def test_explicit_document_codes_only(self):
        code = "000000001234"
        other = "000000005678"
        for text, expected in [
            ("工事コード ００００００００１２３４", "same_code"),
            ("工事 コード： " + other, "code_conflict"),
            ("工事コード " + code + "\n工事コード " + other, "code_conflict"),
            ("工事番号 01234 登録番号 T" + other, "unverified"),
            ("工事コード " + code + "5", "unverified"),
            ("工事コード 1234", "unverified"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(expected, mcp.pages.project_evidence(text, code)["project_check"])

    def test_pdf_bound_to_invoice_path_hash_and_page(self):
        import pymupdf
        pk = self.invoice()
        self.invoice("other", "2026-12-21")
        folder = self.data / "originals" / "2026" / "12" / "inv"
        folder.mkdir(parents=True)
        path = folder / "dummy.pdf"
        with pymupdf.open() as doc:
            cover = doc.new_page()
            cover.insert_text((50, 50), "dummy invoice")
            cover.insert_text((50, 90), "工事コード 000000002222", fontname="japan")
            doc.new_page().draw_rect((20, 20, 80, 80))
            body = doc.tobytes()
        path.write_bytes(body)
        self.con.execute("""
            INSERT INTO invoice_files(invoice_id,original_file_name,stored_file_path,file_type,
                file_hash,file_size,created_at) VALUES (?,'dummy.pdf',?,'PDF',?,?,'')
            """, (pk, str(path), hashlib.sha256(body).hexdigest(), len(body)))
        self.allocation(pk)
        self.con.execute("UPDATE projects SET project_code='000000001111' WHERE id=1")
        detail = self.call("invoice_detail", external_id="inv")
        self.assertEqual("code_conflict", detail["cover_checks"][0]["project_check"])
        self.assertIn("document_warning", detail)
        month = self.call("review_month", month="2027-01")["current"]
        self.assertEqual(1, month["review_count"])
        self.assertIsNone(month["matched_net_yen"])
        self.assertEqual(1, month["document_checks"]["code_conflict"])
        self.assertEqual("inv", self.call(month="all", status="review")["items"][0]["external_id"])
        skipped = self.call("review_month", month="2027-01", check_documents=False)
        self.assertFalse(skipped["scope"]["check_documents"])
        self.assertEqual(2, skipped["current"]["document_checks"]["not_checked"])
        self.assertEqual([], detail["project_work_codes"])
        self.assertNotIn("dummy invoice", str(detail))
        self.assertNotIn("cover_checks", self.call("invoice_detail", external_id="inv", check_documents=False))
        args = dict(external_id="inv", attachment_id=1, page=1)
        tool = "read_invoice_page"
        page = self.call(tool, **args)
        self.assertEqual(2, page["page_count"])
        self.assertIn("dummy invoice", page["text"])
        self.assertEqual("code_conflict", page["project_check"])
        self.assertNotIn(str(path), str(page))
        args.update(page=2)
        self.assertTrue(self.call(tool, **args)["image_recommended"])
        result = mcp.tool_result(self.data, "dbgr_" + tool, dict(args, format="image"))
        image = result["content"][1]
        self.assertEqual("image/jpeg", image["mimeType"])
        self.assertTrue(base64.b64decode(image["data"]).startswith(b"\xff\xd8"))
        self.fails("PAGE_NOT_FOUND", tool, **dict(args, page=3))
        self.fails("ATTACHMENT_UNAVAILABLE", tool, **dict(args, external_id="other"))
        self.fails("ATTACHMENT_UNAVAILABLE", tool, **dict(args, attachment_id=2))
        path.write_bytes(body[:-1] + b"!")
        self.fails("ATTACHMENT_CHANGED", tool, **args)
        bad = self.call("invoice_detail", external_id="inv")
        self.assertEqual("ATTACHMENT_CHANGED", bad["cover_checks"][0]["error"])
        for wrong in (self.data / "copy.pdf", folder.parent / "other" / "copy.pdf"):
            wrong.parent.mkdir(exist_ok=True)
            wrong.write_bytes(body)
            self.con.execute("UPDATE invoice_files SET stored_file_path=?", (str(wrong),))
            self.fails("ATTACHMENT_UNAVAILABLE", tool, **args)


if __name__ == "__main__":
    unittest.main()
