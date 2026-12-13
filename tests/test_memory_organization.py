from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import backend.main as backend_main
from qorvex_core.app.auth import AuthenticatedUser
from qorvex_core.app.knowledge import ObsidianVaultService
from qorvex_core.app.storage import StateStore


class MemoryOrganizationAndIsolationTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="qorvex_mem_org_"))
        self.store = StateStore(self.tmp_dir / "state.db")
        self.vault = ObsidianVaultService(self.tmp_dir / "vault")
        self.auth_mock = MagicMock()
        self.auth_mock.verify_token.return_value = AuthenticatedUser(
            user_id="user-mem", email="mem@example.com"
        )
        self.patches = [
            patch.object(backend_main, "state_store", self.store),
            patch.object(backend_main, "vault_service", self.vault),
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

    def test_memory_scopes_validation_move_and_project_isolation(self):
        proj_a = self.client.post(
            "/api/projects",
            json={"name": "Alpha", "description": "Alpha project"},
            headers=self.headers,
        ).json()
        proj_b = self.client.post(
            "/api/projects",
            json={"name": "Beta", "description": "Beta project"},
            headers=self.headers,
        ).json()

        # Project memory without project_id fails cleanly
        missing_proj = self.client.post(
            "/api/memories",
            json={"scope": "project", "title": "Bad", "content": "Missing proj"},
            headers=self.headers,
        )
        self.assertEqual(missing_proj.status_code, 400)

        # Create Global, Shared, and Project A memories
        mem_global = self.client.post(
            "/api/memories",
            json={
                "scope": "global",
                "title": "Global Style",
                "content": "Prefer concise answers.",
                "category": "preference",
                "tags": ["style", "global"],
                "status": "approved",
            },
            headers=self.headers,
        )
        self.assertEqual(mem_global.status_code, 200)
        self.assertIsNone(mem_global.json()["project_id"])
        self.assertEqual(mem_global.json()["tags"], ["style", "global"])

        mem_shared = self.client.post(
            "/api/memories",
            json={
                "scope": "shared",
                "title": "Shared REST Guide",
                "content": "Return JSON errors under detail.",
                "category": "knowledge",
                "tags": ["api"],
                "status": "approved",
            },
            headers=self.headers,
        )
        self.assertEqual(mem_shared.status_code, 200)
        self.assertIsNone(mem_shared.json()["project_id"])

        mem_a = self.client.post(
            "/api/memories",
            json={
                "scope": "project",
                "project_id": proj_a["id"],
                "title": "Alpha DB",
                "content": "Alpha uses Postgres 16.",
                "category": "decision",
                "tags": ["db"],
                "status": "approved",
            },
            headers=self.headers,
        )
        self.assertEqual(mem_a.status_code, 200)
        mem_a_id = mem_a.json()["id"]

        # Verify Obsidian markdown files written cleanly
        global_md = (self.tmp_dir / "vault" / "01 - Memory" / "global-memory.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Global Style", global_md)
        shared_md = (self.tmp_dir / "vault" / "03 - Knowledge" / "shared-knowledge.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Shared REST Guide", shared_md)

        # Context assembly isolation: Project B must see Global & Shared, NEVER Alpha's memory
        bundle_b = backend_main._build_context_bundle(
            user_id="user-mem",
            conversation_id="conv-b",
            project_id=proj_b["id"],
            latest_query="database style",
            history=[{"role": "user", "content": "Help"}],
            include_vault=True,
        )
        self.assertIn("Global Style: Prefer concise answers.", bundle_b.approved_user_memory)
        self.assertIn("Shared REST Guide: Return JSON errors under detail.", bundle_b.shared_knowledge)
        self.assertEqual(bundle_b.project_memory, [])

        # Move mem_a from Alpha -> Global Memory; project_id clears to None & Alpha context drops it
        moved = self.client.patch(
            f"/api/memories/{mem_a_id}",
            json={"scope": "global", "project_id": None, "tags": ["migrated"]},
            headers=self.headers,
        )
        self.assertEqual(moved.status_code, 200)
        self.assertEqual(moved.json()["scope"], "global")
        self.assertIsNone(moved.json()["project_id"])
        self.assertEqual(moved.json()["tags"], ["migrated"])

        bundle_a_after = backend_main._build_context_bundle(
            user_id="user-mem",
            conversation_id="conv-a",
            project_id=proj_a["id"],
            latest_query="database",
            history=[{"role": "user", "content": "Hi"}],
            include_vault=True,
        )
        self.assertEqual(bundle_a_after.project_memory, [])
        self.assertTrue(
            any("Alpha DB" in item for item in bundle_a_after.approved_user_memory)
        )

        # Delete memory cleanly
        deleted = self.client.delete(f"/api/memories/{mem_a_id}", headers=self.headers)
        self.assertEqual(deleted.status_code, 200)


if __name__ == "__main__":
    unittest.main()
