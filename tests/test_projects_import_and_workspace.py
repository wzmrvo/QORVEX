import io
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from fastapi.testclient import TestClient

import backend.main as backend_main
from qorvex_core.app.auth import AuthenticatedUser
from qorvex_core.app.knowledge import ObsidianVaultService
from qorvex_core.app.storage import StateStore


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, data in entries.items():
            zf.writestr(path, data)
    return buf.getvalue()


class ProjectsImportAndWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="qorvex_proj_imp_"))
        self.store = StateStore(self.tmp_dir / "state.db")
        self.vault = ObsidianVaultService(self.tmp_dir / "vault")
        self.imported_root = self.tmp_dir / "imported"
        self.auth_mock = MagicMock()
        self.auth_mock.verify_token.return_value = AuthenticatedUser(
            user_id="user-p1", email="p1@example.com"
        )
        self.patches = [
            patch.object(backend_main, "state_store", self.store),
            patch.object(backend_main, "vault_service", self.vault),
            patch.object(backend_main, "IMPORTED_PROJECTS_ROOT", self.imported_root),
            patch.object(backend_main, "auth_service", self.auth_mock),
        ]
        for p in self.patches:
            p.start()
        self.client = TestClient(backend_main.app)
        self.headers = {"Authorization": "Bearer valid-token"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_templates_pin_open_and_folder_inspection(self):
        sample_dir = self.tmp_dir / "sample-react-app"
        (sample_dir / "src").mkdir(parents=True)
        (sample_dir / "node_modules" / "pkg").mkdir(parents=True)
        (sample_dir / "package.json").write_text('{"name": "demo"}', encoding="utf-8")
        (sample_dir / "src" / "main.ts").write_text("export const x = 1;", encoding="utf-8")
        (sample_dir / ".env").write_text("SECRET=should_not_appear", encoding="utf-8")

        tpl_res = self.client.get("/api/projects/templates", headers=self.headers)
        self.assertEqual(tpl_res.status_code, 200)
        tpl_ids = {t["id"] for t in tpl_res.json()["templates"]}
        self.assertIn("web_app", tpl_ids)
        self.assertIn("python_service", tpl_ids)

        insp = self.client.post(
            "/api/workspace/inspect-folder",
            json={"path": str(sample_dir)},
            headers=self.headers,
        )
        self.assertEqual(insp.status_code, 200)
        body = insp.json()
        self.assertEqual(body["project_type"], "node_web")
        self.assertIn("package.json", body["config_files"])
        self.assertIn("node_modules", body["skipped_dirs"])
        self.assertFalse(any(e["name"] == ".env" for e in body["entries"]))

        created = self.client.post(
            "/api/projects",
            json={
                "name": "Demo Web App",
                "template": "web_app",
                "workspace_path": str(sample_dir),
                "pinned": True,
            },
            headers=self.headers,
        )
        self.assertEqual(created.status_code, 200)
        proj = created.json()
        self.assertTrue(proj["pinned"])
        self.assertEqual(proj["project_type"], "node_web")
        self.assertTrue(bool(proj["instructions"]))

        opened = self.client.post(f"/api/projects/{proj['id']}/open", headers=self.headers)
        self.assertEqual(opened.status_code, 200)
        self.assertTrue(bool(opened.json()["last_opened_at"]))

    def test_zip_inspect_extract_skips_noise_and_blocks_traversal(self):
        bad_zip = _make_zip({"../../escape.txt": b"evil"})
        bad_res = self.client.post(
            "/api/projects/import-zip/inspect",
            files={"file": ("evil.zip", bad_zip, "application/zip")},
            headers=self.headers,
        )
        self.assertEqual(bad_res.status_code, 403)

        good_zip = _make_zip(
            {
                "my-api/pyproject.toml": b"[project]\nname='my-api'\n",
                "my-api/app/server.py": b"def ok():\n    return True\n",
                "my-api/node_modules/ignored.js": b"console.log('skip');",
                "my-api/.git/config": b"[core]",
                "my-api/.env": b"API_KEY=secret",
            }
        )
        insp = self.client.post(
            "/api/projects/import-zip/inspect",
            files={"file": ("my-api.zip", good_zip, "application/zip")},
            headers=self.headers,
        )
        self.assertEqual(insp.status_code, 200)
        self.assertEqual(insp.json()["project_type"], "python")
        self.assertEqual(insp.json()["file_count"], 2)
        self.assertGreaterEqual(len(insp.json()["skipped_items"]), 3)

        imp = self.client.post(
            "/api/projects/import-zip",
            files={"file": ("my-api.zip", good_zip, "application/zip")},
            data={"name": "Imported API"},
            headers=self.headers,
        )
        self.assertEqual(imp.status_code, 200)
        proj = imp.json()["project"]
        ws = Path(proj["workspace_path"])
        self.assertTrue((ws / "app" / "server.py").exists())
        self.assertFalse((ws / ".env").exists())
        self.assertFalse((ws / "node_modules").exists())


if __name__ == "__main__":
    unittest.main()
