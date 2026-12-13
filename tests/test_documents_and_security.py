import csv
import io
from pathlib import Path
import shutil
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
import openpyxl
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader
from reportlab.pdfgen import canvas

import backend.main as backend_main
from qorvex_core.app.auth import AuthenticatedUser
from qorvex_core.app.documents import (
    DocumentValidationError,
    analyze_spreadsheet_data,
    export_document,
    generate_study_materials,
    parse_document,
)
from qorvex_core.app.knowledge import ObsidianVaultService
from qorvex_core.app.storage import StateStore
from tests.test_baseline import InMemoryConversationRepo


def _make_sample_pdf_bytes(text: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, text)
    c.save()
    return buf.getvalue()


def _make_sample_docx_bytes(text: str) -> bytes:
    doc = DocxDocument()
    doc.add_heading("Lecture 1", level=1)
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_sample_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Scores"
    ws.append(["Student", "Score"])
    ws.append(["Ana", 90])
    ws.append(["Ben", 80])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _make_sample_pptx_bytes() -> bytes:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Slide Title"
    slide.placeholders[1].text_frame.text = "Key slide concept on distributed consensus."
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


class DocumentIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(__file__).resolve().parent / "_tmp_docs"
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_upload_validation_blocks_macros_and_disallowed_types(self):
        with self.assertRaises(DocumentValidationError):
            parse_document("malicious.docm", b"abc")

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml", "<doc/>")
            zf.writestr("word/vbaProject.bin", b"macro")
        with self.assertRaises(DocumentValidationError):
            parse_document("tricky.docx", buf.getvalue())

    def test_parse_pdf_docx_xlsx_csv_pptx_md_and_image_fallback(self):
        pdf = parse_document("notes.pdf", _make_sample_pdf_bytes("Distributed systems guarantee consistency."))
        self.assertIn("Distributed systems", pdf.extracted_text)

        docx = parse_document("notes.docx", _make_sample_docx_bytes("Raft elects a single leader per term."))
        self.assertIn("Raft elects", docx.extracted_text)

        xlsx = parse_document("data.xlsx", _make_sample_xlsx_bytes())
        self.assertEqual(len(xlsx.tables), 1)
        analysis = analyze_spreadsheet_data(xlsx.tables)
        self.assertEqual(analysis["tables"][0]["columns"][1]["stats"]["mean"], 85.0)

        csv_doc = parse_document("items.csv", b"name,qty\npen,4\nbook,6\n")
        self.assertEqual(analyze_spreadsheet_data(csv_doc.tables)["tables"][0]["columns"][1]["stats"]["sum"], 10.0)

        pptx = parse_document("deck.pptx", _make_sample_pptx_bytes())
        self.assertIn("Key slide concept", pptx.extracted_text)

        md = parse_document("readme.md", b"# Heading One\n\nBody knowledge sentence with enough length.")
        self.assertEqual(md.metadata["headings"], ["Heading One"])

        img_buf = io.BytesIO()
        Image.new("RGB", (40, 40), color="black").save(img_buf, format="PNG")
        with patch("shutil.which", return_value=None):
            img_doc = parse_document("scan.png", img_buf.getvalue(), work_dir=self.tmp_dir)
        self.assertEqual(img_doc.status, "ocr_unavailable")
        self.assertTrue(any("OCR engine" in w for w in img_doc.warnings))

    def test_study_material_confidentiality_and_real_exports(self):
        source = (
            "TCP provides reliable ordered delivery over IP networks.\n"
            "UDP provides connectionless low-overhead datagram transport.\n"
            "TLS encrypts transport sessions using asymmetric handshakes."
        )
        with self.assertRaises(PermissionError):
            generate_study_materials(
                title="Private Notes",
                extracted_text=source,
                mode="reviewer",
                ai_generator=lambda _p: "AI text",
                confidential=True,
                model_has_training_warning=True,
            )

        study = generate_study_materials(
            title="Networking",
            extracted_text=source,
            mode="practice_exam",
            ai_generator=None,
        )
        self.assertEqual(study.generation_mode, "local_extractive")
        self.assertIn("[Source-Derived]", study.markdown)

        # Export & read back all 7 formats to verify file integrity
        out_dir = self.tmp_dir / "exports"
        pdf_art = export_document(title="Net", content_markdown=study.markdown, fmt="pdf", output_dir=out_dir)
        self.assertIn("Networking", "\n".join((p.extract_text() or "") for p in PdfReader(pdf_art.file_path).pages))

        docx_art = export_document(title="Net", content_markdown=study.markdown, fmt="docx", output_dir=out_dir)
        self.assertTrue(len(DocxDocument(docx_art.file_path).paragraphs) > 0)

        xlsx_art = export_document(
            title="Net",
            content_markdown=study.markdown,
            fmt="xlsx",
            output_dir=out_dir,
            structured_data=study.structured_items,
        )
        wb = openpyxl.load_workbook(xlsx_art.file_path)
        self.assertIn("Structured Items", wb.sheetnames)
        wb.close()

        csv_art = export_document(
            title="Net",
            content_markdown=study.markdown,
            fmt="csv",
            output_dir=out_dir,
            structured_data=study.structured_items,
        )
        with Path(csv_art.file_path).open("r", encoding="utf-8") as fh:
            self.assertGreater(len(list(csv.reader(fh))), 1)

        pptx_art = export_document(title="Net", content_markdown=study.markdown, fmt="pptx", output_dir=out_dir)
        self.assertGreaterEqual(len(Presentation(pptx_art.file_path).slides), 2)

        md_art = export_document(title="Net", content_markdown=study.markdown, fmt="md", output_dir=out_dir)
        self.assertIn("# Net", Path(md_art.file_path).read_text(encoding="utf-8"))

        txt_art = export_document(title="Net", content_markdown=study.markdown, fmt="txt", output_dir=out_dir)
        self.assertIn("Net", Path(txt_art.file_path).read_text(encoding="utf-8"))


class CrossUserIsolationAndVaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(__file__).resolve().parent / "_tmp_security"
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

        self.repo = InMemoryConversationRepo()
        self.store = StateStore(self.tmp_dir / "state.db")
        self.auth_mock = MagicMock()

        def _verify(token: str) -> AuthenticatedUser:
            if token == "token-a":
                return AuthenticatedUser(user_id="user-a", email="a@example.com")
            if token == "token-b":
                return AuthenticatedUser(user_id="user-b", email="b@example.com")
            raise ValueError("bad token")

        self.auth_mock.verify_token.side_effect = _verify

        self.patches = [
            patch.object(backend_main, "conversation_repository", self.repo),
            patch.object(backend_main, "state_store", self.store),
            patch.object(backend_main, "auth_service", self.auth_mock),
            patch.object(backend_main, "GENERATED_ROOT", self.tmp_dir / "generated"),
        ]
        for p in self.patches:
            p.start()
        self.client = TestClient(backend_main.app)
        self.headers_a = {"Authorization": "Bearer token-a"}
        self.headers_b = {"Authorization": "Bearer token-b"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_cross_user_isolation_across_conversations_memories_documents_and_downloads(self):
        # User A creates conversation, memory, document, and generated export
        conv_a = self.client.post("/api/conversations", json={"title": "Secret A"}, headers=self.headers_a).json()
        mem_a = self.client.post(
            "/api/memories",
            json={"scope": "global", "title": "Key Fact", "content": "Private A", "status": "approved"},
            headers=self.headers_a,
        ).json()
        doc_a = self.client.post(
            "/api/documents/upload",
            files={"file": ("lecture.txt", b"Private lecture content for user A only.", "text/plain")},
            headers=self.headers_a,
        ).json()
        exp_a = self.client.post(
            f"/api/documents/{doc_a['id']}/export",
            json={"format": "pdf", "title": "Export A", "content": "Private PDF body"},
            headers=self.headers_a,
        ).json()

        # User B must see NONE of User A's records and get 404 on every direct access
        self.assertEqual(self.client.get("/api/conversations", headers=self.headers_b).json()["conversations"], [])
        self.assertEqual(self.client.get(f"/api/conversations/{conv_a['id']}", headers=self.headers_b).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/conversations/{conv_a['id']}", headers=self.headers_b).status_code, 404)

        self.assertEqual(self.client.get("/api/memories", headers=self.headers_b).json()["memories"], [])
        self.assertEqual(self.client.patch(f"/api/memories/{mem_a['id']}", json={"status": "rejected"}, headers=self.headers_b).status_code, 404)

        self.assertEqual(self.client.get("/api/documents", headers=self.headers_b).json()["documents"], [])
        self.assertEqual(self.client.get(f"/api/documents/{doc_a['id']}", headers=self.headers_b).status_code, 404)
        self.assertEqual(self.client.get(exp_a["download_url"], headers=self.headers_b).status_code, 404)

        # User A can download their own generated file
        dl_a = self.client.get(exp_a["download_url"], headers=self.headers_a)
        self.assertEqual(dl_a.status_code, 200)
        self.assertTrue(dl_a.content.startswith(b"%PDF"))

    def test_obsidian_vault_service_reads_real_notes(self):
        vault = ObsidianVaultService()
        notes = vault.scan_notes()
        self.assertGreaterEqual(len(notes), 3)
        mem = vault.get_note("QORVEX MEMORY")
        self.assertIsNotNone(mem)
        assert mem is not None
        self.assertIn("qorvex", mem.tags)
        self.assertIn("AI Integrations", mem.wikilinks)


if __name__ == "__main__":
    unittest.main()
