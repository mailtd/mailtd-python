from __future__ import annotations

import hashlib
import json
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

# Allow `python3 -m unittest discover -s sdks/python/tests` without pip install.
SDK_ROOT = Path(__file__).resolve().parent.parent
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

from mailtd import (  # noqa: E402
    DEFAULT_BASE_URL,
    APIError,
    CatchAllNamespace,
    Domain,
    DomainDnsRecord,
    MailTD,
    RuleAction,
    RuleCondition,
    TokensNamespace,
    WebhooksNamespace,
    normalize_api_v2_base_url,
)


RecordedRequest = Dict[str, Any]
RouteHandler = Callable[[RecordedRequest], Tuple[int, Dict[str, str], bytes]]


class _MockServer:
    def __init__(self, handler_fn: RouteHandler) -> None:
        self.handler_fn = handler_fn
        self.requests: List[RecordedRequest] = []
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _dispatch(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw_body = self.rfile.read(length) if length > 0 else b""
                parsed = urlparse(self.path)
                req_record: RecordedRequest = {
                    "method": self.command,
                    "path": parsed.path,
                    "query": parse_qs(parsed.query, keep_blank_values=True),
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": raw_body,
                }
                with outer._lock:
                    outer.requests.append(req_record)
                status, resp_headers, resp_body = outer.handler_fn(req_record)
                self.send_response(status)
                for k, v in resp_headers.items():
                    self.send_header(k, v)
                if "Content-Length" not in {k.title() for k in resp_headers}:
                    self.send_header("Content-Length", str(len(resp_body)))
                self.end_headers()
                if resp_body:
                    self.wfile.write(resp_body)

            def do_GET(self) -> None:
                self._dispatch()

            def do_POST(self) -> None:
                self._dispatch()

            def do_PUT(self) -> None:
                self._dispatch()

            def do_PATCH(self) -> None:
                self._dispatch()

            def do_DELETE(self) -> None:
                self._dispatch()

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}/api/v2"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5.0)


def _json_resp(
    payload: Any, status: int = 200, headers: Optional[Dict[str, str]] = None
) -> Tuple[int, Dict[str, str], bytes]:
    hdrs = {"Content-Type": "application/json", "X-Request-Id": "01950000-0000-7000-8000-000000000001"}
    if headers:
        hdrs.update(headers)
    return status, hdrs, json.dumps(payload).encode("utf-8")


class TestMailTDSDK(unittest.TestCase):
    def test_quick_with_step_up(self) -> None:
        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            if req["path"] == "/api/v2/system-domains":
                return _json_resp({"domains": [{"domain": "other.test"}, {"domain": " Default.TEST ", "default": True}]})
            body = json.loads(req["body"])
            if body["pow"]["d"] == 15:
                return _json_resp({"status": "retry", "required_difficulty": 16, "token": "challenge"})
            return _json_resp({"id": "id", "address": body["address"], "token": "session"}, 201)

        srv = _MockServer(handler)
        self.addCleanup(srv.close)
        delays: List[float] = []
        client = MailTD(base_url=srv.base_url, sleep_fn=delays.append)
        mailbox = client.quick()
        self.assertEqual(delays, [1])
        self.assertEqual(client.token, "")
        self.assertEqual(mailbox.token, "session")
        self.assertTrue(mailbox.address.endswith("@default.test"))
        self.assertRegex(mailbox.password, r"^[A-Za-z0-9]{6}$")
        for pattern in ("[A-Z]", "[a-z]", "[0-9]"):
            self.assertRegex(mailbox.password, pattern)
        self.assertNotIn(mailbox.password, repr(mailbox))
        self.assertNotIn(mailbox.token, repr(mailbox))
        self.assertEqual(len(srv.requests), 3)
        for req, difficulty in zip(srv.requests[1:], [15, 16]):
            self.assertEqual(req["path"], "/api/v2/accounts")
            self.assertNotIn("authorization", req["headers"])
            body = json.loads(req["body"])
            self.assertEqual(body["address"], mailbox.address)
            self.assertEqual(body["password"], mailbox.password)
            proof = body["pow"]
            self.assertEqual(proof["d"], difficulty)
            self.assertEqual(proof.get("token"), "challenge" if difficulty == 16 else None)
            candidate = f"{mailbox.address}{proof['t']}{proof['n']}".encode()
            digest = hashlib.sha256(candidate).digest()
            self.assertEqual(int.from_bytes(digest, "big") >> (256 - difficulty), 0)

    def test_quick_never_replays_or_changes_credentials(self) -> None:
        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            if req["path"] == "/api/v2/system-domains":
                return _json_resp({"domains": [{"domain": "example.org"}]})
            auth = req["headers"].get("authorization")
            if auth == "Bearer td_owner":
                return _json_resp({"id": "id", "address": json.loads(req["body"])["address"], "token": "session"}, 201)
            if auth == "Bearer td_expired":
                return _json_resp({"error": "invalid_token"}, 401)
            return _json_resp({"status": "retry", "required_difficulty": 15 if auth else 24, "token": "challenge"})

        srv = _MockServer(handler)
        self.addCleanup(srv.close)
        for token in ["td_owner", "td_expired", "td_invalid", ""]:
            with self.subTest(token=token):
                count = len(srv.requests)
                client = MailTD(token, base_url=srv.base_url)
                if token == "td_owner":
                    self.assertEqual(client.quick().token, "session")
                else:
                    with self.assertRaises(APIError if token == "td_expired" else ValueError):
                        client.quick()
                self.assertEqual(len(srv.requests), count + 2)
                req = srv.requests[-1]
                self.assertEqual(req["headers"].get("authorization"), "Bearer " + token if token else None)
                self.assertEqual("pow" in json.loads(req["body"]), not token)

    def test_default_base_url_and_token_types(self) -> None:
        default_client = MailTD("td_owner_token")
        self.assertEqual(default_client.base_url, "https://api.mail.td/api/v2")
        self.assertEqual(DEFAULT_BASE_URL, "https://api.mail.td/api/v2")

        seen_auth: List[str] = []
        seen_tenant: List[Optional[str]] = []

        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            seen_auth.append(req["headers"].get("authorization", ""))
            seen_tenant.append(req["headers"].get("x-tenant-id"))
            return _json_resp(
                {
                    "domains": [],
                    "max_custom_domains": 0,
                    "custom_domains_used": 0,
                }
            )

        srv = _MockServer(handler)
        try:
            c1 = MailTD("td_live_abc", base_url=srv.base_url, tenant_id=42)
            c2 = MailTD("td_scoped_xyz", base_url=srv.base_url)
            c1.catchall.list_domains()
            c2.catchall.list_domains()
        finally:
            srv.close()

        self.assertEqual(seen_auth, ["Bearer td_live_abc", "Bearer td_scoped_xyz"])
        self.assertEqual(seen_tenant, ["42", None])

    def test_available_domains_use_only_personal_verified_domains(self) -> None:
        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            auth = req["headers"].get("authorization")
            if req["path"] == "/api/v2/system-domains":
                return _json_resp({"domains": [{"domain": "system.test", "default": True}]})
            if req["path"] == "/api/v2/user/me":
                if auth == "Bearer td_scoped":
                    return _json_resp({"error": "insufficient_scope"}, status=403)
                return _json_resp({"status": "active", "downgraded": auth == "Bearer td_free"})
            if req["path"] == "/api/v2/user/domains" and auth == "Bearer td_owner":
                return _json_resp({"domains": [
                    {"domain": "SYSTEM.test", "verify_status": "verified"},
                    {"domain": "pending.test", "verify_status": "pending"},
                    {"domain": "mine.test", "verify_status": "verified", "verify_token": "hidden"},
                    {"domain": "MINE.test", "verify_status": "verified"},
                ]})
            return _json_resp({"error": "unexpected_request"}, status=400)

        srv = _MockServer(handler)
        self.addCleanup(srv.close)
        for token, calls in [("", 1), ("mailbox.jwt", 1), ("td_free", 2), ("td_owner", 3)]:
            with self.subTest(token=token):
                srv.requests.clear()
                domains = MailTD(token, base_url=srv.base_url).list_available_domains()
                self.assertEqual(len(srv.requests), calls)
                expected = ["system.test", "mine.test"] if token == "td_owner" else ["system.test"]
                self.assertEqual([item.domain for item in domains], expected)
                self.assertTrue(domains[0].default)
                self.assertEqual(domains[-1].custom, token == "td_owner")
                self.assertNotIn("hidden", repr(domains))
        with self.assertRaises(APIError) as exc:
            MailTD("td_scoped", base_url=srv.base_url).list_available_domains()
        self.assertEqual(exc.exception.status, 403)

    def test_invalid_domains_and_exact_gateway(self) -> None:
        server = _MockServer(lambda req: _json_resp({"domains": ["old.test"]}))
        self.addCleanup(server.close)
        gateway = server.base_url.removesuffix("/api/v2") + "/gateway/"
        client = MailTD(base_url=gateway, exact_base_url=True)
        with self.assertRaises(ValueError):
            client.list_system_domains()
        self.assertEqual(server.requests[0]["path"], "/gateway/system-domains")

    def test_rule_action_round_trip(self) -> None:
        for data in ("qa", ["qa", "ci"], {"tag": "qa"}, {"tags": ["ci"]}):
            raw = {"action": "TAG", "action_data": data}
            self.assertEqual(RuleAction.from_dict(raw).to_dict(), raw)
        self.assertEqual(RuleAction("DROP", {}).to_dict(), {"action": "DROP", "action_data": {}})

    def test_write_and_read_with_delete_are_not_retried(self) -> None:
        sleeps: List[float] = []
        srv = _MockServer(lambda req: _json_resp(
            {"error": "busy"}, status=503 if req["method"] == "GET" else 429,
            headers={"Retry-After": "2"},
        ))
        self.addCleanup(srv.close)
        client = MailTD("td_user", base_url=srv.base_url, sleep_fn=sleeps.append)
        for call in (
            lambda: client.create_account("test@system.test", password="test-password"),
            lambda: client.delete_account("box"),
            lambda: client.catchall.get_message("private", "id", delete="0s"),
            lambda: client.catchall.list_messages("private", "qa", delete="1m"),
        ):
            with self.assertRaises(APIError) as exc:
                call()
            self.assertEqual(exc.exception.retry_after, 2)
        self.assertEqual(len(srv.requests), 4)
        self.assertEqual(sleeps, [])

    def test_retry_after_seconds_http_date_and_ratelimit_reset(self) -> None:
        attempts = {"count": 0}
        sleeps: List[float] = []
        future_dt = datetime.now(timezone.utc) + timedelta(seconds=4)
        http_date = format_datetime(future_dt, usegmt=True)

        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            attempts["count"] += 1
            n = attempts["count"]
            if n == 1:
                return _json_resp(
                    {
                        "error": "rate_limited",
                        "message": "rate limit exceeded",
                        "request_id": "req-429-1",
                    },
                    status=429,
                    headers={"Retry-After": "2"},
                )
            if n == 2:
                return _json_resp(
                    {
                        "error": "service_unavailable",
                        "message": "draining",
                        "request_id": "req-503-2",
                    },
                    status=503,
                    headers={"Retry-After": http_date},
                )
            if n == 3:
                return _json_resp(
                    {
                        "error": "rate_limited",
                        "message": "rate limit exceeded",
                        "request_id": "req-429-3",
                    },
                    status=429,
                    headers={"RateLimit-Reset": "5"},
                )
            return _json_resp(
                {
                    "domains": [],
                    "max_custom_domains": 100,
                    "custom_domains_used": 0,
                }
            )

        srv = _MockServer(handler)
        try:
            client = MailTD(
                "td_retry_test",
                base_url=srv.base_url,
                max_retries=3,
                sleep_fn=sleeps.append,
            )
            res = client.catchall.list_domains()
            self.assertEqual(res.max_custom_domains, 100)
        finally:
            srv.close()

        self.assertEqual(attempts["count"], 4)
        self.assertEqual(len(sleeps), 3)
        self.assertAlmostEqual(sleeps[0], 2.0, places=2)
        self.assertGreater(sleeps[1], 0.5)
        self.assertLessEqual(sleeps[1], 5.0)
        self.assertAlmostEqual(sleeps[2], 5.0, places=2)

    def test_api_error_envelope_and_exhausted_retries(self) -> None:
        sleeps: List[float] = []

        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            if req["path"] == "/api/v2/domains":
                return _json_resp(
                    {
                        "error": "plus_required",
                        "message": "Catch-All Plus plan is required for this operation",
                        "request_id": "01950000-0000-7000-8000-000000000099",
                        "details": {"plan": "free_trial", "required": "plus"},
                    },
                    status=402,
                )
            return _json_resp(
                {
                    "error": "service_unavailable",
                    "message": "still overloaded",
                    "request_id": "01950000-0000-7000-8000-000000000100",
                },
                status=503,
            )

        srv = _MockServer(handler)
        try:
            client = MailTD(
                "td_err",
                base_url=srv.base_url,
                max_retries=2,
                backoff_base=0.25,
                sleep_fn=sleeps.append,
            )
            with self.assertRaises(APIError) as ctx:
                client.catchall.create_domain("qa.example.com")
            err = ctx.exception
            self.assertEqual(err.status, 402)
            self.assertEqual(err.code, "plus_required")
            self.assertEqual(err.request_id, "01950000-0000-7000-8000-000000000099")
            self.assertEqual(err.details, {"plan": "free_trial", "required": "plus"})

            with self.assertRaises(APIError) as ctx503:
                client.catchall.get_billing_plan()
            self.assertEqual(ctx503.exception.status, 503)
            self.assertEqual(ctx503.exception.code, "service_unavailable")
            self.assertEqual(sleeps, [0.25, 0.5])
        finally:
            srv.close()

    def test_iter_messages_multipage_cursor_pagination(self) -> None:
        pages = {
            None: {
                "domain": "t-12345678.test.mail.td",
                "to": "*",
                "msgs": [
                    {
                        "id": "01950000-0000-7000-8000-000000000001",
                        "domain_id": 10,
                        "domain": "t-12345678.test.mail.td",
                        "to": "alice",
                        "from": "noreply@example.com",
                        "subject": "Msg 1",
                        "raw_size": 512,
                        "time": "2026-12-12T10:00:00Z",
                    },
                    {
                        "id": "01950000-0000-7000-8000-000000000002",
                        "domain_id": 10,
                        "domain": "t-12345678.test.mail.td",
                        "to": "bob",
                        "from": "noreply@example.com",
                        "subject": "Msg 2",
                        "raw_size": 600,
                        "time": "2026-12-12T09:59:00Z",
                    },
                ],
                "next_cursor": "cur_page_2",
            },
            "cur_page_2": {
                "domain": "t-12345678.test.mail.td",
                "to": "*",
                "msgs": [
                    {
                        "id": "01950000-0000-7000-8000-000000000003",
                        "domain_id": 10,
                        "domain": "t-12345678.test.mail.td",
                        "to": "carol",
                        "from": "noreply@example.com",
                        "subject": "Msg 3",
                        "raw_size": 700,
                        "time": "2026-12-12T09:58:00Z",
                    }
                ],
                "next_cursor": "cur_page_3",
            },
            "cur_page_3": {
                "domain": "t-12345678.test.mail.td",
                "to": "*",
                "msgs": [
                    {
                        "id": "01950000-0000-7000-8000-000000000004",
                        "domain_id": 10,
                        "domain": "t-12345678.test.mail.td",
                        "to": "dave",
                        "from": "noreply@example.com",
                        "subject": "Msg 4",
                        "raw_size": 800,
                        "time": "2026-12-12T09:57:00Z",
                    }
                ],
                "next_cursor": None,
            },
        }

        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            cursor_list = req["query"].get("cursor")
            cur = cursor_list[0] if cursor_list else None
            return _json_resp(pages[cur])

        srv = _MockServer(handler)
        try:
            client = MailTD("td_cursor", base_url=srv.base_url)
            items = list(
                client.catchall.iter_messages(
                    "t-12345678.test.mail.td", "*", limit=2, sort="descending"
                )
            )
            self.assertEqual([m.subject for m in items], ["Msg 1", "Msg 2", "Msg 3", "Msg 4"])
            self.assertEqual(len(srv.requests), 3)
            self.assertEqual(
                srv.requests[0]["path"], "/api/v2/domains/t-12345678.test.mail.td/inboxes/*"
            )
            self.assertNotIn("cursor", srv.requests[0]["query"])
            self.assertEqual(srv.requests[1]["query"]["cursor"], ["cur_page_2"])
            self.assertEqual(srv.requests[2]["query"]["cursor"], ["cur_page_3"])
        finally:
            srv.close()

    def test_inject_email_json_and_rfc822(self) -> None:
        captured: List[Tuple[str, bytes]] = []

        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            captured.append((req["headers"].get("content-type", ""), req["body"]))
            return _json_resp(
                {
                    "status": "ok",
                    "id": "01950000-0000-7000-8000-0000000000aa",
                    "domain": "qa.example.com",
                    "to": "signup",
                }
            )

        srv = _MockServer(handler)
        try:
            client = MailTD("td_write", base_url=srv.base_url)
            r1 = client.catchall.inject_email(
                "qa.example.com",
                "signup",
                {"from": "bot@example.com", "subject": "JSON Test", "text": "Hello"},
            )
            self.assertEqual(r1.status, "ok")
            r2 = client.catchall.inject_email(
                "qa.example.com",
                "signup",
                "From: bot@example.com\r\nSubject: Raw Str\r\n\r\nBody",
            )
            self.assertEqual(r2.to, "signup")
            r3 = client.catchall.inject_email(
                "qa.example.com",
                "signup",
                b"From: bot@example.com\r\nSubject: Raw Bytes\r\n\r\nBody",
            )
            self.assertEqual(r3.domain, "qa.example.com")
        finally:
            srv.close()

        self.assertEqual(captured[0][0], "application/json")
        self.assertEqual(json.loads(captured[0][1].decode("utf-8"))["subject"], "JSON Test")
        self.assertEqual(captured[1][0], "message/rfc822")
        self.assertIn(b"Subject: Raw Str", captured[1][1])
        self.assertEqual(captured[2][0], "message/rfc822")
        self.assertIn(b"Subject: Raw Bytes", captured[2][1])

    def test_all_private_catchall_and_track1_endpoints(self) -> None:
        dom = "qa.example.com"
        msg_id = "01950000-0000-7000-8000-000000000010"
        rule_id = "01950000-0000-7000-8000-000000000020"
        ep_id = "01950000-0000-7000-8000-000000000030"
        tok_id = "01950000-0000-7000-8000-000000000040"
        mem_id = "01950000-0000-7000-8000-000000000050"
        wh_id = "01950000-0000-7000-8000-000000000060"

        domain_dto = {
            "domain_id": 7,
            "domain": dom,
            "status": "active",
            "is_hosted_subdomain": False,
            "verified_at": "2026-12-12T00:00:00Z",
            "verify_token": "mailtd-verify=abc",
            "dns_records": [
                {
                    "type": "TXT",
                    "host": f"_tempmail.{dom}",
                    "value": "tempmail-verify=abc",
                },
                {
                    "type": "MX",
                    "host": dom,
                    "value": "mx.mail.td",
                    "priority": 10,
                },
            ],
            "created_at": "2026-12-11T00:00:00Z",
        }
        rule_dto = {
            "id": rule_id,
            "domain_id": 7,
            "name": "Tag OTP",
            "priority": 10,
            "enabled": True,
            "match_type": "ALL",
            "conditions": [{"field": "subject", "operation": "CONTAINS", "value": "OTP"}],
            "actions": [{"action": "TAG", "action_data": {"tag": "otp"}}],
            "failure_count": 0,
            "last_error": None,
            "created_at": "2026-12-12T00:00:00Z",
            "updated_at": "2026-12-12T00:00:00Z",
        }
        ep_dto = {
            "id": ep_id,
            "domain_id": 7,
            "name": "Inbound Webhook",
            "endpoint_id": "0123456789abcdef0123456789abcdef",
            "hmac_provider": "generic",
            "enabled": True,
            "has_secret": True,
            "created_at": "2026-12-12T00:00:00Z",
            "updated_at": "2026-12-12T00:00:00Z",
        }
        tok_dto = {
            "id": tok_id,
            "name": "CI Runner",
            "access_mode": "catchall_scoped",
            "scope": "admin",
            "last_used_at": None,
            "created_at": "2026-12-12T00:00:00Z",
        }
        wh_dto = {
            "id": wh_id,
            "scope": "catchall",
            "kind": "http",
            "name": "CI Hook",
            "url": "https://hooks.example.com/events",
            "events": ["catchall.message.received"],
            "domain_id": 7,
            "domain_name": dom,
            "subscribe_all": True,
            "enabled": True,
            "status": "active",
            "failure_count": 0,
            "rule_count": 0,
            "created_at": "2026-12-12T00:00:00Z",
            "updated_at": "2026-12-12T00:00:00Z",
        }
        mem_dto = {
            "id": mem_id,
            "user_id": None,
            "invited_email": "qa@example.com",
            "role": "member",
            "status": "pending",
            "created_at": "2026-12-12T00:00:00Z",
        }

        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            m, p = req["method"], req["path"]
            # Track 1 compat
            if (m, p) == ("GET", "/api/v2/system-domains"):
                return _json_resp({"domains": [{"domain": "mail.td", "default": True}, {"domain": "inbox.td"}]})
            if (m, p) == ("POST", "/api/v2/token"):
                return _json_resp({"id": "acc-1", "address": "u@mail.td", "token": "jwt-1"})
            if (m, p) == ("POST", "/api/v2/accounts"):
                return _json_resp({"id": "acc-1", "address": "u@mail.td", "token": "jwt-1"}, status=201)
            if (m, p) == ("GET", "/api/v2/accounts/acc-1"):
                return _json_resp({"id": "acc-1", "address": "u@mail.td"})
            if (m, p) == ("DELETE", "/api/v2/accounts/acc-1"):
                return 204, {}, b""
            if (m, p) == ("GET", "/api/v2/accounts/acc-1/messages"):
                return _json_resp({"messages": [], "page": 1})
            if (m, p) == ("GET", "/api/v2/accounts/acc-1/messages/m-1"):
                return _json_resp({"id": "m-1", "subject": "Hi"})
            if (m, p) == ("DELETE", "/api/v2/accounts/acc-1/messages/m-1"):
                return 204, {}, b""
            if (m, p) == ("GET", "/api/v2/user/me"):
                return _json_resp({"user_id": "u-1", "email": "owner@example.com"})
            if (m, p) == ("GET", "/api/v2/history/mailboxes"):
                return _json_resp({"mailboxes": [], "next_cursor": ""})
            if (m, p) == ("POST", "/api/v2/history/mailboxes/acc-1/switch"):
                return _json_resp({"id": "acc-1", "address": "u@mail.td", "token": "jwt-switched"})

            # Domains
            if (m, p) == ("GET", "/api/v2/domains"):
                return _json_resp({"domains": [domain_dto], "max_custom_domains": 100, "custom_domains_used": 1})
            if (m, p) == ("POST", "/api/v2/domains"):
                return _json_resp(domain_dto, status=201)
            if (m, p) == ("GET", f"/api/v2/domains/{dom}"):
                return _json_resp(domain_dto)
            if (m, p) == ("POST", f"/api/v2/domains/{dom}/verify"):
                return _json_resp({"domain": domain_dto, "mx_verified": True, "txt_verified": True})
            if (m, p) == ("POST", f"/api/v2/domains/{dom}/switch-mode"):
                body = json.loads(req["body"].decode("utf-8"))
                return _json_resp(
                    {
                        "domain": dom,
                        "mode": body["target_mode"],
                        "status": "active",
                        "domain_id": 7 if body["target_mode"] == "catchall" else None,
                        "track1_domain_id": "01950000-0000-7000-8000-000000000099" if body["target_mode"] == "mailbox" else None,
                        "deleted_messages": 4 if body["target_mode"] == "mailbox" else None,
                    }
                )
            if (m, p) == ("DELETE", f"/api/v2/domains/{dom}"):
                return _json_resp({"domain": dom, "status": "deleting", "deleted_messages": 12, "async_reap_scheduled": True}, status=202)

            # Inboxes & Messages
            if (m, p) in (("GET", f"/api/v2/domains/{dom}/inboxes"), ("GET", f"/api/v2/domains/{dom}/inboxes/alice")):
                return _json_resp({"domain": dom, "to": "alice", "msgs": [], "next_cursor": None})
            if (m, p) == ("DELETE", f"/api/v2/domains/{dom}/inboxes/alice"):
                return _json_resp({"status": "ok", "count": 3})
            if (m, p) == ("DELETE", f"/api/v2/domains/{dom}/inboxes"):
                return _json_resp({"status": "ok", "count": 10})
            if (m, p) in (
                ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}"),
                ("GET", f"/api/v2/domains/{dom}/inboxes/alice/messages/{msg_id}"),
            ):
                return _json_resp(
                    {
                        "id": msg_id,
                        "domain_id": 7,
                        "domain": dom,
                        "to": "alice",
                        "from": "sender@example.com",
                        "subject": "Welcome",
                        "raw_size": 1024,
                        "time": "2026-12-12T10:00:00Z",
                        "headers": {"subject": "Welcome"},
                        "text_plain": "Hello plain",
                        "text_html": "<p>Hello html</p>",
                        "attachments": [
                            {
                                "att_id": "att-0",
                                "filename": "report.pdf",
                                "content_type": "application/pdf",
                                "content_disposition": "attachment",
                                "decoded_size": 4,
                            }
                        ],
                        "tags": ["welcome"],
                    }
                )
            if (m, p) == ("DELETE", f"/api/v2/domains/{dom}/messages/{msg_id}"):
                return _json_resp({"status": "ok", "count": 1})
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}/headers"):
                return _json_resp({"id": msg_id, "headers": {"x-test": "1"}})
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}/links"):
                return _json_resp({"id": msg_id, "links": ["https://mail.td/verify"]})
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}/linksfull"):
                return _json_resp({"id": msg_id, "links": [{"href": "https://mail.td/verify", "text": "Verify"}]})
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}/smtplog"):
                return _json_resp({"id": msg_id, "smtplog": ["220 mx.mail.td ESMTP", "250 OK"]})
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}/text"):
                return 200, {"Content-Type": "text/plain; charset=utf-8"}, b"Hello text"
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}/textplain"):
                return 200, {"Content-Type": "text/plain; charset=utf-8"}, b"Hello plain"
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}/texthtml"):
                return 200, {"Content-Type": "text/html; charset=utf-8"}, b"<p>Hello html</p>"
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}/raw"):
                return 200, {"Content-Type": "message/rfc822"}, b"From: a@b\r\n\r\nRawEml"
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}/attachments"):
                return _json_resp(
                    {
                        "id": msg_id,
                        "attachments": [
                            {
                                "att_id": "att-0",
                                "filename": "report.pdf",
                                "content_type": "application/pdf",
                                "content_disposition": "attachment",
                                "decoded_size": 4,
                            }
                        ],
                    }
                )
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/messages/{msg_id}/attachments/att-0"):
                return 200, {"Content-Type": "application/pdf"}, b"%PDF"

            # Rules
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/rules"):
                return _json_resp({"rules": [rule_dto]})
            if (m, p) == ("POST", f"/api/v2/domains/{dom}/rules"):
                return _json_resp(rule_dto, status=201)
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/rules/{rule_id}"):
                return _json_resp(rule_dto)
            if (m, p) == ("PUT", f"/api/v2/domains/{dom}/rules/{rule_id}"):
                return _json_resp({**rule_dto, "priority": 5})
            if (m, p) == ("DELETE", f"/api/v2/domains/{dom}/rules/{rule_id}"):
                return 204, {}, b""
            if (m, p) == ("POST", f"/api/v2/domains/{dom}/rules/{rule_id}/enable"):
                return _json_resp({**rule_dto, "enabled": True})
            if (m, p) == ("POST", f"/api/v2/domains/{dom}/rules/{rule_id}/disable"):
                return _json_resp({**rule_dto, "enabled": False})
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/rules/{rule_id}/deliveries"):
                return _json_resp(
                    {
                        "deliveries": [
                            {
                                "msg_id": msg_id,
                                "action": "WEBHOOK",
                                "status": "ok",
                                "http_status": 200,
                                "error": None,
                                "attempt": 1,
                                "timestamp": "2026-12-12T10:01:00Z",
                            }
                        ]
                    }
                )

            # Inbound Webhooks
            if (m, p) == ("GET", "/api/v2/inbound-endpoints"):
                return _json_resp({"endpoints": [ep_dto]})
            if (m, p) == ("GET", f"/api/v2/inbound-endpoints/{ep_id}"):
                return _json_resp(ep_dto)
            if (m, p) == ("POST", "/api/v2/inbound-endpoints"):
                payload = json.loads(req["body"].decode("utf-8")) if req["body"] else {}
                sec = payload.get("signing_secret") or "whsec_1"
                return _json_resp({"endpoint": ep_dto, "signing_secret": sec}, status=201)
            if (m, p) == ("POST", f"/api/v2/inbound-endpoints/{ep_id}/rotate"):
                payload = json.loads(req["body"].decode("utf-8")) if req["body"] else {}
                sec = payload.get("signing_secret") or "whsec_2"
                return _json_resp({"endpoint": ep_dto, "signing_secret": sec})
            if (m, p) == ("DELETE", f"/api/v2/inbound-endpoints/{ep_id}"):
                return 204, {}, b""

            # Unified Tokens
            if (m, p) == ("GET", "/api/v2/tokens"):
                return _json_resp({"tokens": [tok_dto]})
            if (m, p) == ("GET", f"/api/v2/tokens/{tok_id}"):
                return _json_resp(tok_dto)
            if (m, p) == ("POST", "/api/v2/tokens"):
                return _json_resp({"token_info": tok_dto, "token": "td_secret123"}, status=201)
            if (m, p) == ("DELETE", f"/api/v2/tokens/{tok_id}"):
                return 204, {}, b""

            # Unified Outbound Webhooks
            if (m, p) == ("GET", "/api/v2/webhooks"):
                return _json_resp(
                    {
                        "webhooks": [wh_dto],
                        "mailboxes_limit": 1,
                        "mailboxes_used": 0,
                        "catchall_limit": 50,
                        "catchall_used": 1,
                        "mailboxes_allowed": True,
                    }
                )
            if (m, p) == ("GET", f"/api/v2/webhooks/{wh_id}"):
                return _json_resp(wh_dto)
            if (m, p) == ("POST", "/api/v2/webhooks"):
                return _json_resp({"webhook": wh_dto, "signing_secret": "whsec_u1"}, status=201)
            if (m, p) == ("PUT", f"/api/v2/webhooks/{wh_id}"):
                return _json_resp({**wh_dto, "name": "CI Hook Updated"})
            if (m, p) == ("DELETE", f"/api/v2/webhooks/{wh_id}"):
                return 204, {}, b""
            if (m, p) == ("POST", f"/api/v2/webhooks/{wh_id}/rotate"):
                return _json_resp({"webhook": wh_dto, "signing_secret": "whsec_u2"})
            if (m, p) == ("POST", f"/api/v2/webhooks/{wh_id}/enable"):
                return _json_resp({**wh_dto, "enabled": True, "status": "active"})
            if (m, p) == ("POST", f"/api/v2/webhooks/{wh_id}/disable"):
                return _json_resp({**wh_dto, "enabled": False, "status": "disabled"})
            if (m, p) == ("GET", f"/api/v2/webhooks/{wh_id}/deliveries"):
                return _json_resp(
                    {
                        "deliveries": [
                            {
                                "id": "d1",
                                "event_type": "catchall.message.received",
                                "event_id": "evt_1",
                                "status": "ok",
                                "status_code": 200,
                                "attempt": 1,
                                "duration_ms": 12,
                                "created_at": "2026-12-12T10:00:00Z",
                            }
                        ]
                    }
                )
            if (m, p) == ("POST", f"/api/v2/webhooks/{wh_id}/test"):
                return _json_resp({"ok": True, "status_code": 200, "duration_ms": 20})

            # Team, Billing, Stats, Load Test
            if (m, p) == ("GET", "/api/v2/teams"):
                return _json_resp(
                    {
                        "active_teams": [{"tenant_id": 1, "plan_id": "plus", "role": "owner", "is_personal": True}],
                        "pending_invitations": [],
                    }
                )
            if (m, p) == ("GET", "/api/v2/team/members"):
                return _json_resp({"members": [mem_dto]})
            if (m, p) == ("POST", "/api/v2/team/members"):
                return _json_resp(mem_dto, status=201)
            if (m, p) == ("PATCH", f"/api/v2/team/members/{mem_id}"):
                return _json_resp({**mem_dto, "role": "admin"})
            if (m, p) == ("DELETE", f"/api/v2/team/members/{mem_id}"):
                return 204, {}, b""
            if (m, p) == ("GET", "/api/v2/billing/plan"):
                return _json_resp(
                    {
                        "account_tier": "plus",
                        "workspace_plan": "plus",
                        "workspace_role": "owner",
                        "catchall_provisioned": True,
                        "plus_status": "active",
                        "plus_paid_until": "2027-01-01T00:00:00Z",
                        "plus_cancel_at_period_end": False,
                        "limits": {
                            "max_custom_domains": 100,
                            "storage_limit_bytes": 104857600,
                            "max_msg_size_bytes": 26214400,
                            "daily_read_limit": None,
                            "daily_receive_limit": 10000,
                            "smtp_rps_limit": 100,
                            "api_rps_limit": 100,
                            "max_seats": 10,
                        },
                        "usage": {
                            "storage_used_bytes": 1024,
                            "daily_reads_used": 5,
                            "daily_received": 12,
                            "custom_domains_count": 1,
                            "active_seats": 2,
                        },
                    }
                )
            if (m, p) == ("GET", "/api/v2/team/stats"):
                return _json_resp(
                    {
                        "days": 14,
                        "stats": [
                            {
                                "date": "2026-12-12",
                                "received_count": 10,
                                "dropped_count": 1,
                                "injected_count": 2,
                                "inbound_webhook_count": 3,
                                "api_reads_count": 4,
                                "webhook_deliveries_ok": 5,
                                "webhook_deliveries_err": 0,
                                "bytes_received": 4096,
                            }
                        ],
                    }
                )
            if (m, p) == ("POST", f"/api/v2/domains/{dom}/load-test/start"):
                return _json_resp(
                    {
                        "session_id": "01950000-0000-7000-8000-000000000060",
                        "target_prefix": "lt-abc-",
                        "token_header": "X-Load-Test-Token",
                        "active": True,
                        "domain": dom,
                        "recipient_prefix": "lt-abc-",
                        "header_token": "tok-lt",
                        "max_duration_secs": None,
                        "max_rps": 100,
                        "idle_timeout_secs": 600,
                        "total_messages": 0,
                        "total_bytes": 0,
                        "rps": 0.0,
                        "latency_p50_ms": 0.0,
                        "latency_p95_ms": 0.0,
                        "latency_p99_ms": 0.0,
                        "started_at": "2026-12-12T10:00:00Z",
                        "expires_at": "2026-12-12T10:15:00Z",
                    }
                )
            if (m, p) == ("GET", f"/api/v2/domains/{dom}/load-test/status"):
                return _json_resp(
                    {
                        "active": True,
                        "domain": dom,
                        "recipient_prefix": "lt-abc-",
                        "header_token": "tok-lt",
                        "total_messages": 500,
                        "total_bytes": 250000,
                        "rps": 9.8,
                        "latency_p50_ms": 4.2,
                        "latency_p95_ms": 11.5,
                        "latency_p99_ms": 18.0,
                        "started_at": "2026-12-12T10:00:00Z",
                        "expires_at": "2026-12-12T10:15:00Z",
                    }
                )
            if (m, p) == ("POST", f"/api/v2/domains/{dom}/load-test/stop"):
                return _json_resp(
                    {
                        "stopped": True,
                        "final_status": {
                            "active": False,
                            "domain": dom,
                            "total_messages": 500,
                            "total_bytes": 250000,
                            "rps": 9.8,
                            "latency_p50_ms": 4.2,
                            "latency_p95_ms": 11.5,
                            "latency_p99_ms": 18.0,
                        },
                    }
                )

            return _json_resp({"error": "not_found", "message": f"unhandled {m} {p}", "request_id": "req-404"}, status=404)

        srv = _MockServer(handler)
        try:
            client = MailTD("td_all_routes", base_url=srv.base_url)

            # Track 1
            self.assertEqual(client.list_system_domains(), ["mail.td", "inbox.td"])
            self.assertEqual(client.exchange_token("u@mail.td", password="pw")["token"], "jwt-1")
            self.assertEqual(client.create_account("u@mail.td", password="pw")["id"], "acc-1")
            self.assertEqual(client.get_account("acc-1")["address"], "u@mail.td")
            self.assertEqual(client.list_account_messages("acc-1", page=1)["page"], 1)
            self.assertEqual(client.get_account_message("acc-1", "m-1")["subject"], "Hi")
            client.delete_account_message("acc-1", "m-1")
            client.delete_account("acc-1")
            self.assertEqual(client.get_user_me()["email"], "owner@example.com")
            self.assertFalse(hasattr(client, "get_history"))
            self.assertEqual(client.list_history_mailboxes(page_size=10)["mailboxes"], [])
            self.assertEqual(client.switch_history_mailbox("acc-1")["token"], "jwt-switched")

            # Catch-All Domains
            dom_list = client.catchall.list_domains()
            self.assertEqual(len(dom_list.domains), 1)
            self.assertEqual(len(dom_list.domains[0].dns_records), 2)
            self.assertEqual(dom_list.domains[0].dns_records[0], DomainDnsRecord(type="TXT", host=f"_tempmail.{dom}", value="tempmail-verify=abc", priority=None))
            self.assertEqual(dom_list.domains[0].dns_records[1], DomainDnsRecord(type="MX", host=dom, value="mx.mail.td", priority=10))
            self.assertEqual(client.catchall.create_domain(dom).domain, dom)
            self.assertEqual(client.catchall.get_domain(dom).domain_id, 7)
            self.assertTrue(client.catchall.verify_domain(dom).mx_verified)
            switched = client.catchall.switch_domain_mode(dom, "mailbox")
            self.assertEqual(switched.mode, "mailbox")
            self.assertEqual(switched.track1_domain_id, "01950000-0000-7000-8000-000000000099")
            self.assertEqual(switched.deleted_messages, 4)
            self.assertEqual(client.catchall.delete_domain(dom).deleted_messages, 12)

            # Catch-All Inboxes & Messages
            self.assertEqual(client.catchall.list_messages(dom).domain, dom)
            self.assertEqual(client.catchall.wait_for_email(dom, "alice", wait="5s").to, "alice")
            self.assertEqual(client.catchall.get_message(dom, msg_id).subject, "Welcome")
            self.assertEqual(client.catchall.get_message(dom, msg_id, inbox="alice", delete="10s").tags, ["welcome"])
            self.assertEqual(client.catchall.get_headers(dom, msg_id).headers["x-test"], "1")
            self.assertEqual(client.catchall.get_links(dom, msg_id).links, ["https://mail.td/verify"])
            self.assertEqual(client.catchall.get_links_full(dom, msg_id).links[0]["text"], "Verify")
            self.assertEqual(len(client.catchall.get_smtp_log(dom, msg_id).smtplog), 2)
            self.assertEqual(client.catchall.get_text(dom, msg_id), "Hello text")
            self.assertEqual(client.catchall.get_text_plain(dom, msg_id), "Hello plain")
            self.assertEqual(client.catchall.get_text_html(dom, msg_id), "<p>Hello html</p>")
            self.assertEqual(client.catchall.get_raw(dom, msg_id), b"From: a@b\r\n\r\nRawEml")
            self.assertEqual(client.catchall.list_attachments(dom, msg_id).attachments[0].filename, "report.pdf")
            self.assertEqual(client.catchall.download_attachment(dom, msg_id, "att-0"), b"%PDF")
            self.assertEqual(client.catchall.delete_message(dom, msg_id).count, 1)
            self.assertEqual(client.catchall.delete_inbox(dom, "alice").count, 3)
            self.assertEqual(client.catchall.delete_all_inboxes(dom).count, 10)

            # Catch-All Rules
            self.assertEqual(len(client.catchall.list_rules(dom)), 1)
            self.assertEqual(client.catchall.get_rule(dom, rule_id).name, "Tag OTP")
            created_rule = client.catchall.create_rule(
                dom,
                "Tag OTP",
                "ALL",
                [RuleAction("TAG", {"tag": "otp"})],
                priority=10,
                conditions=[RuleCondition("subject", "CONTAINS", "OTP")],
            )
            self.assertEqual(created_rule.id, rule_id)
            self.assertEqual(client.catchall.update_rule(dom, rule_id, priority=5).priority, 5)
            self.assertTrue(client.catchall.enable_rule(dom, rule_id).enabled)
            self.assertFalse(client.catchall.disable_rule(dom, rule_id).enabled)
            self.assertEqual(client.catchall.list_rule_deliveries(dom, rule_id)[0].http_status, 200)
            client.catchall.delete_rule(dom, rule_id)

            # Catch-All Inbound Endpoints
            self.assertEqual(len(client.catchall.list_inbound_endpoints()), 1)
            self.assertEqual(client.catchall.get_inbound_endpoint(ep_id).hmac_provider, "generic")
            self.assertEqual(
                client.catchall.create_inbound_endpoint(
                    7, hmac_provider="generic", signing_secret="whsec_byo_py_12345"
                ).signing_secret,
                "whsec_byo_py_12345",
            )
            self.assertEqual(client.catchall.rotate_inbound_endpoint(ep_id).signing_secret, "whsec_2")
            self.assertEqual(
                client.catchall.rotate_inbound_endpoint(
                    ep_id, signing_secret="whsec_rot_py_67890"
                ).signing_secret,
                "whsec_rot_py_67890",
            )
            client.catchall.delete_inbound_endpoint(ep_id)

            # Unified Tokens (`client.tokens` + compat `client.catchall.*_token*`)
            self.assertEqual(len(client.tokens.list()), 1)
            self.assertEqual(client.tokens.get(tok_id).access_mode, "catchall_scoped")
            self.assertEqual(
                client.tokens.create(
                    "CI Runner", access_mode="catchall_scoped"
                ).token,
                "td_secret123",
            )
            client.tokens.delete(tok_id)
            self.assertEqual(len(client.catchall.list_tokens()), 1)

            # Unified Outbound Webhooks (`client.webhooks`)
            wh_list = client.webhooks.list()
            self.assertEqual(wh_list.catchall_limit, 50)
            self.assertEqual(client.webhooks.get(wh_id).id, wh_id)
            self.assertEqual(
                client.webhooks.create(
                    "catchall",
                    "https://hooks.example.com/events",
                    kind="http",
                    name="CI Hook",
                    subscribe_all=True,
                ).signing_secret,
                "whsec_u1",
            )
            self.assertEqual(
                client.webhooks.update(wh_id, name="CI Hook Updated").name,
                "CI Hook Updated",
            )
            self.assertEqual(client.webhooks.rotate(wh_id).signing_secret, "whsec_u2")
            self.assertFalse(client.webhooks.disable(wh_id).enabled)
            self.assertTrue(client.webhooks.enable(wh_id).enabled)
            self.assertEqual(len(client.webhooks.list_deliveries(wh_id)), 1)
            self.assertTrue(client.webhooks.test(wh_id).ok)
            client.webhooks.delete(wh_id)

            # Catch-All Teams, Billing, Stats, Load Test
            self.assertEqual(client.catchall.list_teams().active_teams[0].plan_id, "plus")
            self.assertEqual(len(client.catchall.list_members()), 1)
            self.assertEqual(client.catchall.invite_member("qa@example.com", "member").status, "pending")
            self.assertEqual(client.catchall.update_member_role(mem_id, "admin").role, "admin")
            client.catchall.remove_member(mem_id)
            plan = client.catchall.get_billing_plan()
            self.assertEqual(plan.workspace_plan, "plus")
            self.assertIsNotNone(plan.usage)
            self.assertEqual(client.catchall.get_team_stats(days=14).days, 14)
            lt = client.catchall.start_load_test(dom, 15)
            self.assertEqual(lt.target_prefix, "lt-abc-")
            self.assertEqual(client.catchall.get_load_test_status(dom).total_messages, 500)
            self.assertIsNone(lt.max_duration_secs)
            self.assertEqual(lt.idle_timeout_secs, 600)
            self.assertTrue(client.catchall.stop_load_test(dom, lt.session_id).stopped)
            self.assertEqual(srv.requests[-1]["query"]["session_id"], [lt.session_id])
        finally:
            srv.close()

    def test_explicit_exclusions_no_totp_public_or_activate(self) -> None:
        forbidden_substrings = ("totp", "2fa", "public", "activate")
        for cls in (MailTD, CatchAllNamespace, TokensNamespace, WebhooksNamespace):
            public_attrs = [name for name in dir(cls) if not name.startswith("_")]
            for attr in public_attrs:
                lower = attr.lower()
                for forbidden in forbidden_substrings:
                    self.assertNotIn(
                        forbidden,
                        lower,
                        f"Forbidden symbol '{attr}' found on {cls.__name__}",
                    )
        self.assertFalse(hasattr(MailTD, "get_history"))

    def test_normalize_api_v2_base_url(self) -> None:
        cases = [
            ("", "https://api.mail.td/api/v2"),
            ("https://api.mail.td", "https://api.mail.td/api/v2"),
            ("https://api.mail.td/", "https://api.mail.td/api/v2"),
            ("https://api.mail.td/api", "https://api.mail.td/api/v2"),
            ("https://api.mail.td/api/", "https://api.mail.td/api/v2"),
            ("https://api.mail.td/api/v2", "https://api.mail.td/api/v2"),
            ("https://api.mail.td/api/v2/", "https://api.mail.td/api/v2"),
            ("https://api.mail.td/api/v2/api/v2", "https://api.mail.td/api/v2"),
            ("https://api.mail.td/api/v2/api/v2/", "https://api.mail.td/api/v2"),
            ("http://127.0.0.1:8080", "http://127.0.0.1:8080/api/v2"),
            ("http://127.0.0.1:8080/proxy", "http://127.0.0.1:8080/proxy/api/v2"),
            ("http://127.0.0.1:8080/proxy/api", "http://127.0.0.1:8080/proxy/api/v2"),
        ]
        for raw, expected in cases:
            self.assertEqual(normalize_api_v2_base_url(raw), expected, f"raw={raw!r}")
            self.assertEqual(MailTD("td_norm", base_url=raw).base_url, expected, f"raw={raw!r}")

    def test_list_messages_and_wait_for_email_long_poll_timeout(self) -> None:
        seen_timeouts: List[Optional[float]] = []

        client = MailTD("td_wait", base_url="https://api.mail.td", timeout=15.0)

        def fake_request_json(
            method: str,
            path: str,
            *,
            params: Any = None,
            timeout: Optional[float] = None,
            **kwargs: Any,
        ) -> Dict[str, Any]:
            seen_timeouts.append(timeout)
            return {"domain": "qa.example.com", "to": "alice", "msgs": [], "next_cursor": None}

        client._request_json = fake_request_json  # type: ignore[method-assign]

        client.catchall.list_messages("qa.example.com", "alice", wait="60s")
        client.catchall.wait_for_email("qa.example.com", "alice", wait="45s")
        client.catchall.list_messages("qa.example.com", "alice", wait="2s")
        client.catchall.list_messages("qa.example.com", "alice")

        self.assertEqual(seen_timeouts, [70.0, 55.0, 15.0, None])

    def test_domain_dns_records_optional_for_hosted_subdomain(self) -> None:
        hosted = Domain.from_dict(
            {
                "domain_id": 1,
                "domain": "t-12345678.test.mail.td",
                "status": "active",
                "is_hosted_subdomain": True,
                "created_at": "2026-12-12T00:00:00Z",
            }
        )
        self.assertEqual(hosted.dns_records, [])

    def test_webhook_update_nullable_domain_id(self) -> None:
        bodies: List[Dict[str, Any]] = []

        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            payload = json.loads(req["body"].decode("utf-8"))
            bodies.append(payload)
            return _json_resp(
                {
                    "id": "wh-1",
                    "scope": "catchall",
                    "kind": "http",
                    "name": payload.get("name", "Hook"),
                    "url": "https://hooks.example.com/events",
                    "events": ["catchall.message.received"],
                    "domain_id": payload.get("domain_id"),
                    "subscribe_all": True,
                    "enabled": True,
                    "status": "active",
                    "failure_count": 0,
                    "rule_count": 0,
                    "created_at": "2026-12-12T00:00:00Z",
                    "updated_at": "2026-12-12T00:00:00Z",
                }
            )

        srv = _MockServer(handler)
        try:
            client = MailTD("td_wh", base_url=srv.base_url)
            # 1. Omit domain_id -> key absent (leave untouched)
            client.webhooks.update("wh-1", name="Renamed")
            # 2. Explicit domain_id=None -> sends `"domain_id": null` (clear to workspace-wide)
            client.webhooks.update("wh-1", domain_id=None)
            # 3. Explicit domain_id=7 -> sends `"domain_id": 7`
            client.webhooks.update("wh-1", domain_id=7)
        finally:
            srv.close()

        self.assertEqual(bodies[0], {"name": "Renamed"})
        self.assertNotIn("domain_id", bodies[0])
        self.assertEqual(bodies[1], {"domain_id": None})
        self.assertIn("domain_id", bodies[1])
        self.assertEqual(bodies[2], {"domain_id": 7})

    def test_track1_list_account_messages_sends_only_page(self) -> None:
        seen_queries: List[Dict[str, List[str]]] = []

        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            seen_queries.append(req["query"])
            return _json_resp({"messages": [], "page": 2})

        srv = _MockServer(handler)
        try:
            client = MailTD("td_t1", base_url=srv.base_url)
            res = client.list_account_messages("acc-1", page=2)
            self.assertEqual(res["page"], 2)
        finally:
            srv.close()

        self.assertEqual(seen_queries, [{"page": ["2"]}])
        self.assertNotIn("limit", seen_queries[0])

    def test_context_manager_and_close(self) -> None:
        close_calls: List[bool] = []

        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            return _json_resp(
                {
                    "domains": [],
                    "max_custom_domains": 0,
                    "custom_domains_used": 0,
                }
            )

        srv = _MockServer(handler)
        try:
            client = MailTD("td_ctx", base_url=srv.base_url)
            orig_close = client.close

            def tracked_close() -> None:
                close_calls.append(True)
                orig_close()

            client.close = tracked_close  # type: ignore[method-assign]

            with client as entered:
                self.assertIs(entered, client)
                res = entered.catchall.list_domains()
                self.assertEqual(res.domains, [])

            self.assertEqual(len(close_calls), 1)
            # Calling close() directly is safe and idempotent.
            client.close()
            self.assertEqual(len(close_calls), 2)
        finally:
            srv.close()

    def test_numeric_wait_serialization_timeout_and_validation(self) -> None:
        from mailtd.catchall import _format_wait_param, _parse_wait_seconds

        self.assertIsNone(_parse_wait_seconds(None))
        self.assertEqual(_parse_wait_seconds("30s"), 30.0)
        self.assertEqual(_parse_wait_seconds("500ms"), 0.5)
        self.assertEqual(_parse_wait_seconds(30), 30.0)
        self.assertEqual(_parse_wait_seconds(2.5), 2.5)
        self.assertEqual(_parse_wait_seconds(0), 0.0)

        self.assertEqual(_format_wait_param(30), "30s")
        self.assertEqual(_format_wait_param(2.5), "3s")
        self.assertEqual(_format_wait_param(30.0), "30s")
        self.assertEqual(_format_wait_param(0), "0s")
        self.assertEqual(_format_wait_param("30s"), "30s")

        for bad in (-1, -0.5, float("nan"), float("inf"), True, False, "", "   ", "abc"):
            with self.assertRaises(ValueError, msg=f"expected ValueError for {bad!r}"):
                _parse_wait_seconds(bad)  # type: ignore[arg-type]
            with self.assertRaises(ValueError, msg=f"expected ValueError for {bad!r}"):
                _format_wait_param(bad)  # type: ignore[arg-type]

        seen_params: List[Any] = []
        seen_timeouts: List[Optional[float]] = []

        client = MailTD("td_wait_num", base_url="https://api.mail.td", timeout=15.0)

        def fake_request_json(
            method: str,
            path: str,
            *,
            params: Any = None,
            timeout: Optional[float] = None,
            **kwargs: Any,
        ) -> Dict[str, Any]:
            seen_params.append(params)
            seen_timeouts.append(timeout)
            return {"domain": "qa.example.com", "to": "alice", "msgs": [], "next_cursor": None}

        client._request_json = fake_request_json  # type: ignore[method-assign]

        client.catchall.list_messages("qa.example.com", "alice", wait=30)
        client.catchall.list_messages("qa.example.com", "alice", wait=2.5)
        client.catchall.wait_for_email("qa.example.com", "alice", wait=45)
        client.catchall.wait_for_email("qa.example.com", "alice", wait="30s")

        self.assertEqual(
            seen_params,
            [
                {"wait": "30s"},
                {"wait": "3s"},
                {"wait": "45s"},
                {"wait": "30s"},
            ],
        )
        self.assertEqual(seen_timeouts, [40.0, 15.0, 55.0, 40.0])

        with self.assertRaises(ValueError):
            client.catchall.list_messages("qa.example.com", "alice", wait="invalid")


    def test_private_sse(self) -> None:
        frames = iter([
            b': keepalive\r\n\r\nevent: message\r\ndata: {"id":"1",\r\ndata: "sender":"A"}\r\n\r\n'
            b'event: reconnect\ndata: {"retry_ms":9}\n\n',
            b'data: {"id":"2"}\n\nevent: quota_exceeded\ndata: {"error":"quota_exceeded"}\n\n',
        ])

        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            if req["path"].endswith("/inboxes/x%2By"):
                return _json_resp({"domain": "d", "to": "x+y", "msgs": [
                    {"id": mid, "domain_id": 1, "domain": "d", "to": "x+y", "from": "B", "time": "t"}
                    for mid in ("2", "1")
                ]})
            return 200, {"Content-Type": "text/event-stream; charset=utf-8"}, next(frames)

        server = _MockServer(handler)
        self.addCleanup(server.close)
        delays: List[float] = []
        client = MailTD("td_test", base_url=server.base_url, tenant_id=9, sleep_fn=delays.append)
        stream = client.catchall.stream_messages("private", "x+y", backfill=True)
        self.assertEqual(next(stream)["sender"], "A")
        self.assertEqual(next(stream)["sender"], "B")
        with self.assertRaises(APIError) as caught:
            next(stream)
        self.assertEqual(caught.exception.code, "quota_exceeded")
        self.assertEqual(delays, [0.009])
        self.assertEqual(len(server.requests), 3)
        for req in server.requests:
            self.assertEqual(req["headers"]["authorization"], "Bearer td_test")
            self.assertEqual(req["headers"]["x-tenant-id"], "9")
            self.assertNotIn("token", req["query"])
        self.assertEqual(server.requests[0]["path"], "/api/v2/domains/private/stream/x%2By")
        self.assertEqual(server.requests[0]["headers"]["accept"], "text/event-stream")

    def test_stream_http_errors(self) -> None:
        responses = iter([
            _json_resp({"error": "busy"}, 503, {"Retry-After": "1"}),
            _json_resp({"error": "insufficient_scope"}, 403),
        ])
        server = _MockServer(lambda _: next(responses))
        self.addCleanup(server.close)
        delays: List[float] = []
        client = MailTD("td", base_url=server.base_url, sleep_fn=delays.append)
        with self.assertRaises(APIError) as caught:
            next(client.catchall.stream_messages("private"))
        self.assertEqual(caught.exception.code, "insufficient_scope")
        self.assertEqual(delays, [1])
        self.assertEqual(len(server.requests), 2)

    def test_sse_cancel_and_retry_limit(self) -> None:
        server = _MockServer(lambda req: (200, {"Content-Type": "text/event-stream"}, b'data: {"id":"x"}\n\n'))
        self.addCleanup(server.close)
        client = MailTD("td", base_url=server.base_url, max_retries=1, sleep_fn=lambda _: None)
        stop = threading.Event()
        stream = client.catchall.stream_messages("private", cancel=stop)
        self.assertEqual(next(stream)["id"], "x")
        stop.set()
        self.assertEqual(list(stream), [])
        self.assertEqual(len(server.requests), 1)
        with self.assertRaises(ConnectionError):
            list(client.catchall.stream_messages("private"))
        self.assertEqual(len(server.requests), 3)

    def test_mailbox_operations_and_scope(self) -> None:
        def handler(req: RecordedRequest) -> Tuple[int, Dict[str, str], bytes]:
            path = req["path"]
            if path.endswith("/user/accounts"):
                return _json_resp({"accounts": [{"id": "a"}], "next_cursor": "c"})
            if path.endswith("/tokens"):
                return _json_resp({"token": "td_new", "token_info": {
                    "id": "t", "name": "ci", "access_mode": "catchall_scoped", "scope": "read", "created_at": "t",
                }})
            if path.endswith("/inboxes/x"):
                return _json_resp({"dropped": True, "status": "dropped", "domain": "d", "to": "x"})
            if path.endswith(("/source", "/attachments/0")):
                return 200, {}, b"\xff\x00"
            if req["method"] in ("PUT", "DELETE"):
                return 204, {}, b""
            return _json_resp({"messages": [{"id": "m", "from": None, "sender": "Alice", "subject": "Test"}]})

        server = _MockServer(handler)
        self.addCleanup(server.close)
        client = MailTD("td_test", base_url=server.base_url)
        self.assertEqual(client.list_user_accounts(cursor="a+b")["next_cursor"], "c")
        self.assertEqual(server.requests[0]["query"]["cursor"], ["a+b"])
        self.assertEqual(client.get_account_message_source("a", "m/x"), b"\xff\x00")
        self.assertEqual(client.download_account_attachment("a", "m", 0), b"\xff\x00")
        client.mark_account_message_read("a", "m")
        client.clear_account_messages("a")
        self.assertEqual([(r["method"], r["path"]) for r in server.requests[1:]], [
            ("GET", "/api/v2/accounts/a/messages/m%2Fx/source"),
            ("GET", "/api/v2/accounts/a/messages/m/attachments/0"),
            ("PUT", "/api/v2/accounts/a/messages/m/read"),
            ("DELETE", "/api/v2/accounts/a/messages"),
        ])
        self.assertEqual(client.wait_for_account_email("a", subject="te", sender="AL")["id"], "m")
        self.assertIsNone(client.wait_for_account_email("a", subject="absent", timeout=0))
        with self.assertRaises(ValueError):
            client.tokens.create("ci", access_mode="personal_full", scope="read")
        client.catchall.create_token("ci", access_mode="catchall_scoped", scope="read")
        self.assertEqual(json.loads(server.requests[-1]["body"]),
                         {"name": "ci", "access_mode": "catchall_scoped", "scope": "read"})
        drop = client.catchall.inject_email("d", "x", "raw")
        self.assertEqual((drop.dropped, drop.status, drop.domain, drop.to, drop.id),
                         (True, "dropped", "d", "x", None))


if __name__ == "__main__":
    unittest.main()
