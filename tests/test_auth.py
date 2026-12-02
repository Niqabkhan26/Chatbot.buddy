"""Unit and integration tests for authentication, session cookies, and rate limiting."""

from __future__ import annotations

import time
import unittest

from fastapi.testclient import TestClient

from app import auth, config
from app.main import app
from tests.helpers import cleanup_isolated_env, create_isolated_env


class AuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir, self.test_settings = create_isolated_env()

    def tearDown(self) -> None:
        cleanup_isolated_env(self.tmp_dir)

    def test_verify_password_constant_time(self) -> None:
        self.assertTrue(auth.verify_password("unit-test-password"))
        self.assertFalse(auth.verify_password("wrong-password"))
        self.assertFalse(auth.verify_password(""))

    def test_session_token_lifecycle_and_tampering(self) -> None:
        token = auth.create_session_token()
        self.assertTrue(auth.verify_session_token(token))

        # Tamper signature
        payload_b64, sig = token.split(".", 1)
        flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
        self.assertFalse(auth.verify_session_token(f"{payload_b64}.{flipped}"))
        self.assertFalse(auth.verify_session_token("malformed"))
        self.assertFalse(auth.verify_session_token(None))

    def test_expired_session_token_rejected(self) -> None:
        original_ttl = self.test_settings.session_ttl_seconds
        expired = config.Settings(
            **{**self.test_settings.__dict__, "session_ttl_seconds": -5}
        )
        auth.settings = expired
        try:
            token = auth.create_session_token()
            self.assertFalse(auth.verify_session_token(token))
        finally:
            auth.settings = config.Settings(
                **{**self.test_settings.__dict__, "session_ttl_seconds": original_ttl}
            )

    def test_rate_limiter_unit(self) -> None:
        limiter = auth.LoginRateLimiter(max_attempts=3, window_seconds=60)
        self.assertEqual(limiter.check_blocked("1.2.3.4"), 0)
        for _ in range(3):
            limiter.record_failure("1.2.3.4")
        self.assertGreater(limiter.check_blocked("1.2.3.4"), 0)
        limiter.reset("1.2.3.4")
        self.assertEqual(limiter.check_blocked("1.2.3.4"), 0)

    def test_protected_routes_and_login_flow(self) -> None:
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/auth/me").json(), {"authenticated": False})
            self.assertEqual(client.get("/api/chats").status_code, 401)
            self.assertEqual(client.get("/api/settings").status_code, 401)
            self.assertEqual(client.get("/api/memories").status_code, 401)
            self.assertEqual(
                client.post("/api/uploads", files={"file": ("a.txt", b"hi", "text/plain")}).status_code,
                401,
            )

            for _ in range(auth.MAX_LOGIN_ATTEMPTS):
                resp = client.post("/api/auth/login", json={"password": "bad"})
                self.assertEqual(resp.status_code, 401)

            blocked = client.post("/api/auth/login", json={"password": "bad"})
            self.assertEqual(blocked.status_code, 429)
            self.assertIn("retry-after", blocked.headers)

            auth.login_rate_limiter.reset("testclient")
            ok = client.post("/api/auth/login", json={"password": "unit-test-password"})
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(client.get("/api/auth/me").json(), {"authenticated": True})
            self.assertEqual(client.get("/api/chats").status_code, 200)

            out = client.post("/api/auth/logout")
            self.assertEqual(out.status_code, 200)
            self.assertEqual(client.get("/api/chats").status_code, 401)


if __name__ == "__main__":
    unittest.main()
