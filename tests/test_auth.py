from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fastapi.testclient import TestClient

from app.api.auth import create_access_token, decode_access_token, hash_password, verify_password
from app.api.errors import ApiProblem
from app.api.main import create_app
from app.api.settings import Settings


API = "/api/v1"
SOURCE = "def hello():\n    return 'world'\n"


class AuthTests(unittest.TestCase):
    def test_password_hashing_and_token_validation(self):
        pw_hash = hash_password("StrongPass123!")
        self.assertTrue(verify_password("StrongPass123!", pw_hash))
        self.assertFalse(verify_password("WrongPass", pw_hash))
        self.assertFalse(verify_password("StrongPass123!", None))

        from uuid import uuid4

        uid = uuid4()
        token = create_access_token(uid, "alice", "test-secret", 60)
        decoded_id, decoded_name = decode_access_token(token, "test-secret")
        self.assertEqual(decoded_id, uid)
        self.assertEqual(decoded_name, "alice")

        with self.assertRaises(ApiProblem) as ctx:
            decode_access_token(token + "tampered", "test-secret")
        self.assertEqual(ctx.exception.status, 401)

        expired = create_access_token(uid, "alice", "test-secret", -10)
        with self.assertRaises(ApiProblem) as exp_ctx:
            decode_access_token(expired, "test-secret")
        self.assertEqual(exp_ctx.exception.code, "token_expired")

    def test_auth_registration_login_and_cross_user_isolation(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            local_root = root / "sources"
            local_root.mkdir()
            for name in ("repo_a", "repo_b"):
                d = local_root / name
                d.mkdir()
                (d / "mod.py").write_text(SOURCE, encoding="utf-8")

            settings = Settings(
                data_dir=root / "api",
                local_root=local_root,
                auth_enabled=True,
                auth_secret="unit-test-secret",
            )
            with TestClient(create_app(settings), base_url="http://localhost") as client:
                # Unauthenticated access rejected
                unauth = client.get(f"{API}/repositories")
                self.assertEqual(unauth.status_code, 401)

                # Register Alice
                alice_reg = client.post(
                    f"{API}/auth/register",
                    json={"username": "alice", "password": "AlicePassword123", "display_name": "Alice"},
                )
                self.assertEqual(alice_reg.status_code, 201, alice_reg.text)
                alice_token = alice_reg.json()["access_token"]
                alice_headers = {"Authorization": f"Bearer {alice_token}"}

                # Duplicate username rejected
                dup = client.post(
                    f"{API}/auth/register",
                    json={"username": "alice", "password": "AlicePassword123"},
                )
                self.assertEqual(dup.status_code, 409)

                # Login Bob
                bob_reg = client.post(
                    f"{API}/auth/register",
                    json={"username": "bob", "password": "BobPassword123"},
                )
                self.assertEqual(bob_reg.status_code, 201)
                bob_login = client.post(
                    f"{API}/auth/login",
                    json={"username": "bob", "password": "BobPassword123"},
                )
                self.assertEqual(bob_login.status_code, 200)
                bob_headers = {"Authorization": f"Bearer {bob_login.json()['access_token']}"}

                # /auth/me returns Alice
                me_resp = client.get(f"{API}/auth/me", headers=alice_headers)
                self.assertEqual(me_resp.status_code, 200)
                self.assertEqual(me_resp.json()["username"], "alice")

                # Alice registers repo_a; Bob registers repo_b
                repo_a = client.post(
                    f"{API}/repositories",
                    headers=alice_headers,
                    json={"name": "Alice Repo", "source": {"kind": "local", "path": "repo_a"}},
                )
                self.assertEqual(repo_a.status_code, 201)
                # Security headers present on POST response
                self.assertEqual(repo_a.headers.get("x-content-type-options"), "nosniff")
                self.assertEqual(repo_a.headers.get("x-frame-options"), "DENY")

                repo_b = client.post(
                    f"{API}/repositories",
                    headers=bob_headers,
                    json={"name": "Bob Repo", "source": {"kind": "local", "path": "repo_b"}},
                )
                self.assertEqual(repo_b.status_code, 201)

                # List is scoped per user
                alice_list = client.get(f"{API}/repositories", headers=alice_headers).json()
                self.assertEqual(alice_list["total"], 1)
                self.assertEqual(alice_list["items"][0]["id"], repo_a.json()["id"])

                # Bob cannot access or delete Alice's repository
                forbidden_get = client.get(
                    f"{API}/repositories/{repo_a.json()['id']}",
                    headers=bob_headers,
                )
                self.assertEqual(forbidden_get.status_code, 403)
                forbidden_del = client.delete(
                    f"{API}/repositories/{repo_a.json()['id']}",
                    headers=bob_headers,
                )
                self.assertEqual(forbidden_del.status_code, 403)
