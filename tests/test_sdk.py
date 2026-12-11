"""Tests for v2.1.0 SDK features: bare-username create, auto password,
null-safe list parsing, auth_results parsing, and Pro mail-auth settings.
"""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from mailtd import MailTD, MailAuthResults, MailAuthSettings
from mailtd.crypto import derive_auth_key


class MockAPIHandler(BaseHTTPRequestHandler):
    calls = []

    def _read(self):
        n = int(self.headers.get("Content-Length", "0"))
        return self.rfile.read(n) if n else b""

    def _respond(self, status, payload=None):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        body = b"" if payload is None else json.dumps(payload).encode()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        MockAPIHandler.calls.append(("GET", self.path, self.headers.get("Authorization"), None))
        if self.path == "/api/domains":
            self._respond(
                200,
                {
                    "domains": [
                        {
                            "id": "d-1",
                            "domain": "dbker.com",
                            "default": False,
                            "sort_order": 0,
                            "pro_only": True,
                        }
                    ]
                },
            )
        elif self.path.startswith("/api/accounts/acc-1/messages/msg-1"):
            self._respond(
                200,
                {
                    "id": "msg-1",
                    "sender": "noreply@github.com",
                    "from": "GitHub <noreply@github.com>",
                    "subject": "Verify code",
                    "address": "alice@dbker.com",
                    "size": 512,
                    "created_at": "2026-12-11T00:00:00Z",
                    "text_body": "Hello",
                    "html_body": "<p>Hello</p>",
                    "attachments": None,
                    "auth_results": {
                        "spf": "pass",
                        "dkim": "pass",
                        "dmarc": "pass",
                        "dkim_domain": "github.com",
                        "from_domain": "github.com",
                    },
                },
            )
        elif self.path.startswith("/api/accounts/acc-1/messages") or self.path.startswith(
            "/api/user/accounts/acc-1/messages"
        ):
            self._respond(
                200,
                {
                    "messages": [
                        {
                            "id": "msg-1",
                            "sender": "noreply@github.com",
                            "from": "GitHub <noreply@github.com>",
                            "subject": "Verify code",
                            "preview_text": "Hello",
                            "size": 512,
                            "is_read": False,
                            "created_at": "2026-12-11T00:00:00Z",
                            "auth_results": {
                                "spf": "pass",
                                "dkim": "fail",
                                "dmarc": "pass",
                            },
                        }
                    ],
                    "page": 1,
                },
            )
        elif self.path == "/api/user/mail-auth":
            self._respond(200, {"verify_enabled": True, "reject_spoofed": False})
        elif self.path == "/api/user/me":
            self._respond(
                200,
                {
                    "id": "u-1",
                    "email": "pro@example.com",
                    "plan": "pro",
                    "role": "user",
                    "status": "active",
                    "max_domains": 100,
                    "ops_used": 10,
                    "ops_limit": 100000,
                    "domain_count": 2,
                    "created_at": "2026-12-01T00:00:00Z",
                    "downgraded": False,
                    "mail_auth_verify": True,
                    "mail_auth_reject_spoofed": False,
                },
            )
        else:
            self._respond(404, {"error": "not_found"})

    def do_POST(self):
        raw = self._read()
        body = json.loads(raw) if raw else None
        MockAPIHandler.calls.append(("POST", self.path, self.headers.get("Authorization"), body))
        if self.path == "/api/accounts":
            self._respond(
                200,
                {
                    "id": "acc-1",
                    "address": body["address"],
                    "token": "jwt-tok",
                },
            )
        else:
            self._respond(404, {"error": "not_found"})

    def do_PUT(self):
        raw = self._read()
        body = json.loads(raw) if raw else None
        MockAPIHandler.calls.append(("PUT", self.path, self.headers.get("Authorization"), body))
        if self.path == "/api/user/mail-auth":
            self._respond(
                200,
                {
                    "verify_enabled": body["verify_enabled"],
                    "reject_spoofed": body["reject_spoofed"],
                },
            )
        else:
            self._respond(204)

    def log_message(self, *args, **kw):
        pass


class _MockServer:
    def __enter__(self):
        self.httpd = HTTPServer(("127.0.0.1", 0), MockAPIHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}"
        MockAPIHandler.calls = []
        return self

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()


class TestSDKV21(unittest.TestCase):
    def test_create_bare_username_draws_domain_and_derives_auth_key(self):
        with _MockServer() as srv:
            with MailTD("td_pro_tok", base_url=srv.base_url) as c:
                res = c.accounts.create("alice", password="secret123")
                self.assertEqual(res.address, "alice@dbker.com")
                self.assertIsNone(res.password)
                self.assertEqual(len(MockAPIHandler.calls), 2)
                self.assertEqual(MockAPIHandler.calls[0][:3], ("GET", "/api/domains", "Bearer td_pro_tok"))
                post_body = MockAPIHandler.calls[1][3]
                self.assertEqual(post_body["address"], "alice@dbker.com")
                self.assertEqual(post_body["auth_key"], derive_auth_key("alice@dbker.com", "secret123"))

    def test_create_bare_username_auto_generates_password_when_omitted(self):
        with _MockServer() as srv:
            with MailTD("td_pro_tok", base_url=srv.base_url) as c:
                res = c.accounts.create("bob")
                self.assertEqual(res.address, "bob@dbker.com")
                self.assertIsNotNone(res.password)
                self.assertEqual(len(res.password), 12)
                post_body = MockAPIHandler.calls[1][3]
                self.assertEqual(post_body["auth_key"], derive_auth_key("bob@dbker.com", res.password))

    def test_create_full_address_skips_domains_call(self):
        with _MockServer() as srv:
            with MailTD("td_pro_tok", base_url=srv.base_url) as c:
                res = c.accounts.create("carol@myco.com", password="pw")
                self.assertEqual(res.address, "carol@myco.com")
                self.assertEqual(len(MockAPIHandler.calls), 1)
                self.assertEqual(MockAPIHandler.calls[0][0], "POST")

    def test_create_rejects_invalid_inputs_and_empty_password(self):
        c = MailTD("td_pro_tok", base_url="http://unused")
        for bad in ["", "   ", "@dbker.com", "alice@", "a@b@c.com", "alice bob"]:
            with self.assertRaises(ValueError):
                c.accounts.create(bad, password="pw")
        with self.assertRaises(ValueError):
            c.accounts.create("alice", password="")
        c.close()

    def test_messages_null_attachments_and_auth_results(self):
        with _MockServer() as srv:
            with MailTD("td_pro_tok", base_url=srv.base_url) as c:
                detail = c.messages.get("acc-1", "msg-1")
                self.assertEqual(detail.attachments, [])
                self.assertIsInstance(detail.auth_results, MailAuthResults)
                self.assertEqual(detail.auth_results.spf, "pass")
                self.assertEqual(detail.auth_results.dkim, "pass")
                self.assertEqual(detail.auth_results.dmarc, "pass")
                self.assertEqual(detail.auth_results.dkim_domain, "github.com")

                msgs, page = c.messages.list("acc-1")
                self.assertEqual(page, 1)
                self.assertEqual(msgs[0].auth_results.dkim, "fail")

                pmsgs, _ = c.user.list_account_messages("acc-1")
                self.assertEqual(pmsgs[0].auth_results.dmarc, "pass")

    def test_user_mail_auth_and_profile(self):
        with _MockServer() as srv:
            with MailTD("td_pro_tok", base_url=srv.base_url) as c:
                me = c.user.get_me()
                self.assertTrue(me.mail_auth_verify)
                self.assertFalse(me.mail_auth_reject_spoofed)

                settings = c.user.get_mail_auth()
                self.assertEqual(settings, MailAuthSettings(verify_enabled=True, reject_spoofed=False))

                updated = c.user.update_mail_auth(verify_enabled=True, reject_spoofed=True)
                self.assertEqual(updated, MailAuthSettings(verify_enabled=True, reject_spoofed=True))


if __name__ == "__main__":
    unittest.main()
