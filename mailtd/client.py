from __future__ import annotations

import hashlib
import json
import math
import secrets
import string
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPResponse
from types import TracebackType
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple, Type

from .catchall import CatchAllNamespace, TokensNamespace, WebhooksNamespace
from .errors import APIError, parse_error_response
from .types import MailboxDomain, QuickMailbox

DEFAULT_BASE_URL = "https://api.mail.td/api/v2"
DEFAULT_USER_AGENT = "mailtd-python/3.1.0"
RETRYABLE_STATUS_CODES = frozenset({429, 503})
_INITIAL_DIFFICULTY = 15
_MAX_DIFFICULTY = 23
_MAX_STEP_UPS = 3


def _quick_password() -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        password = "".join(secrets.choice(alphabet) for _ in range(6))
        if any(map(str.isupper, password)) and any(map(str.islower, password)) and any(map(str.isdigit, password)):
            return password


def _mailbox_proof(address: str, difficulty: int, challenge: str) -> Dict[str, Any]:
    """Hash the normalized address, Unix seconds and decimal nonce without separators."""
    timestamp = int(time.time())
    prefix = f"{address}{timestamp}".encode()
    # A 24-bit prefix covers every difficulty supported by the server.
    limit = (1 << (24 - difficulty)).to_bytes(3, "big")
    nonce = 0
    while hashlib.sha256(prefix + str(nonce).encode()).digest()[:3] >= limit:
        nonce += 1
    proof: Dict[str, Any] = {"t": timestamp, "n": str(nonce), "d": difficulty}
    if challenge:
        proof["token"] = challenge
    return proof


def normalize_api_v2_base_url(base_url: str) -> str:
    """Normalize a Mail.td base URL so it cleanly ends with `/api/v2` without doubling."""
    trimmed = base_url.strip().rstrip("/")
    if not trimmed:
        return DEFAULT_BASE_URL
    while trimmed.endswith("/api/v2/api/v2"):
        trimmed = trimmed[: -len("/api/v2")]
    if trimmed.endswith("/api/v2"):
        return trimmed
    if trimmed.endswith("/api"):
        return f"{trimmed}/v2"
    return f"{trimmed}/api/v2"


def _header_get(headers: Mapping[str, str], name: str) -> Optional[str]:
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v
    return None


def parse_retry_after(
    value: Optional[str], *, now: Optional[datetime] = None
) -> Optional[float]:
    """Parse HTTP `Retry-After` header (seconds or IMF-fixdate / RFC 2822 HTTP-date)."""
    if not value:
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        secs = float(raw)
        return max(0.0, secs)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    ref = now if now is not None else datetime.now(timezone.utc)
    return max(0.0, (dt - ref).total_seconds())


def parse_ratelimit_reset(
    value: Optional[str], *, now_ts: Optional[float] = None
) -> Optional[float]:
    """Parse IETF `RateLimit-Reset` header (seconds until reset, or Unix epoch fallback)."""
    if not value:
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        num = float(raw)
    except ValueError:
        return None
    if num > 1_000_000_000:
        ref = now_ts if now_ts is not None else time.time()
        return max(0.0, num - ref)
    return max(0.0, num)


def _messages_path(account_id: str, message_id: Optional[str] = None) -> str:
    path = "/accounts/" + urllib.parse.quote(account_id, safe="") + "/messages"
    if message_id is not None:
        path += "/" + urllib.parse.quote(message_id, safe="")
    return path


class MailTD:
    """Mail.td API v2 client (pure Python stdlib, supports unified `td_` and legacy `tm_pro_` tokens)."""

    def __init__(
        self,
        token: str = "",
        *,
        base_url: str = DEFAULT_BASE_URL,
        exact_base_url: bool = False,
        max_retries: int = 3,
        timeout: float = 30.0,
        tenant_id: Optional[int] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        backoff_base: float = 0.5,
        max_backoff: float = 30.0,
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> None:
        self.token = token
        self.base_url = base_url.strip().rstrip("/") if exact_base_url else normalize_api_v2_base_url(base_url)
        if not self.base_url:
            raise ValueError("An exact API base URL is required")
        self.max_retries = max(0, int(max_retries))
        self.timeout = float(timeout)
        self.tenant_id = tenant_id
        self._sleep_fn = sleep_fn
        self._backoff_base = float(backoff_base)
        self._max_backoff = float(max_backoff)
        self._user_agent = user_agent
        self.catchall = CatchAllNamespace(self)
        self.tokens = TokensNamespace(self)
        self.webhooks = WebhooksNamespace(self)

    def close(self) -> None:
        """Close the client and release any associated resources."""
        return None

    def __enter__(self) -> MailTD:
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        self.close()

    def _compute_retry_delay(
        self, headers: Mapping[str, str], attempt: int
    ) -> Tuple[float, Optional[float]]:
        retry_after = parse_retry_after(_header_get(headers, "Retry-After"))
        if retry_after is not None:
            return retry_after, retry_after
        reset_delay = parse_ratelimit_reset(_header_get(headers, "RateLimit-Reset"))
        if reset_delay is not None:
            return reset_delay, reset_delay
        delay = min(self._backoff_base * (2**attempt), self._max_backoff)
        return delay, None

    def _build_url(
        self, path: str, params: Optional[Mapping[str, Any]] = None
    ) -> str:
        rel = path if path.startswith("/") else f"/{path}"
        url = f"{self.base_url}{rel}"
        if params:
            pairs = [
                (k, str(v))
                for k, v in params.items()
                if v is not None
            ]
            if pairs:
                url = f"{url}?{urllib.parse.urlencode(pairs)}"
        return url

    def _headers(self) -> Dict[str, str]:
        req_headers: Dict[str, str] = {
            "User-Agent": self._user_agent,
            "Accept": "*/*",
        }
        if self.token:
            req_headers["Authorization"] = f"Bearer {self.token}"
        if self.tenant_id is not None:
            req_headers["X-Tenant-Id"] = str(self.tenant_id)
        return req_headers

    def _open(self, request: urllib.request.Request, timeout: float) -> HTTPResponse:
        try:
            return urllib.request.urlopen(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            with exc:
                raise parse_error_response(exc.code, exc.read(), dict(exc.headers or {})) from None

    def _request_raw(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json_body: Optional[Any] = None,
        raw_body: Optional[bytes] = None,
        content_type: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> Tuple[bytes, Dict[str, str]]:
        url = self._build_url(path, params)
        req_headers = self._headers()
        if headers:
            req_headers.update(headers)

        body_bytes: Optional[bytes] = None
        if json_body is not None:
            body_bytes = json.dumps(json_body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        elif raw_body is not None:
            body_bytes = raw_body
            if content_type:
                req_headers["Content-Type"] = content_type

        effective_timeout = self.timeout if timeout is None else float(timeout)

        # A GET with ?delete also schedules a write. Never replay that request.
        retryable = method.upper() in ("GET", "HEAD") and (not params or params.get("delete") is None)
        attempt = 0
        while True:
            req = urllib.request.Request(
                url=url,
                data=body_bytes,
                headers=req_headers,
                method=method.upper(),
            )
            try:
                with self._open(req, effective_timeout) as resp:
                    return resp.read(), dict(resp.headers)
            except APIError as exc:
                delay, exc.retry_after = self._compute_retry_delay(exc.headers, attempt)
                if not retryable or exc.status not in RETRYABLE_STATUS_CODES or attempt >= self.max_retries:
                    raise
                self._sleep_fn(delay)
                attempt += 1

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Mapping[str, Any]] = None,
        json_body: Optional[Any] = None,
        raw_body: Optional[bytes] = None,
        content_type: Optional[str] = None,
        headers: Optional[Mapping[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> Any:
        merged_headers = {"Accept": "application/json"}
        if headers:
            merged_headers.update(headers)
        raw, _ = self._request_raw(
            method,
            path,
            params=params,
            json_body=json_body,
            raw_body=raw_body,
            content_type=content_type,
            headers=merged_headers,
            timeout=timeout,
        )
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))

    # ── Personal Mailboxes ───────────────────────────────────────────────────

    def _system_domains(self) -> List[MailboxDomain]:
        data = self._request_json("GET", "/system-domains")
        if not isinstance(data, dict) or not isinstance(data.get("domains"), list):
            raise ValueError("Missing system domains")
        domains = []
        for item in data["domains"]:
            if not isinstance(item, dict) or not isinstance(item.get("domain"), str) or not item["domain"]:
                raise ValueError("Invalid system domain name")
            domains.append(MailboxDomain(
                domain=item["domain"], id=item.get("id"), default=item.get("default", False),
                pro_only=item.get("pro_only", False), sort_order=item.get("sort_order", 0),
            ))
        return domains

    def list_system_domains(self) -> List[str]:
        """Return the system domain names allowed for this credential."""
        return [item.domain for item in self._system_domains()]

    def list_available_domains(self) -> List[MailboxDomain]:
        """Include verified custom domains owned by the active Pro user."""
        domains = self._system_domains()
        if not self.token.startswith(("td_", "tm_pro_")):
            return domains
        me = self.get_user_me()
        if me.get("status") != "active" or me.get("downgraded") is not False:
            return domains

        own = self._request_json("GET", "/user/domains")
        if not isinstance(own, dict) or not isinstance(own.get("domains"), list):
            raise ValueError("Missing personal domains")
        seen = {item.domain.lower() for item in domains}
        for item in own["domains"]:
            if item["verify_status"] != "verified":
                continue
            name = item["domain"]
            if not isinstance(name, str) or not name:
                raise ValueError("Invalid personal domain name")
            if name.lower() not in seen:
                seen.add(name.lower())
                domains.append(MailboxDomain(domain=name, id=item.get("id"), custom=True))
        return domains

    def exchange_token(
        self,
        address: str,
        *,
        password: Optional[str] = None,
        auth_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Exchange mailbox credentials for a mailbox JWT (`POST /api/v2/token`)."""
        body: Dict[str, Any] = {"address": address}
        if password is not None:
            body["password"] = password
        if auth_key is not None:
            body["auth_key"] = auth_key
        return self._request_json("POST", "/token", json_body=body)

    def quick(self) -> QuickMailbox:
        """Create a random mailbox. Without a token, solve proof of work locally.

        The returned mailbox token is separate from this client's credentials.
        """
        domains = [d for d in self._system_domains() if self.token or not d.pro_only]
        if not domains:
            raise ValueError("No system domains available")
        domain = next((item.domain for item in domains if item.default), domains[0].domain).strip()
        if not domain:
            raise ValueError("Invalid system domain name")
        address = f"{secrets.token_hex(10)}@{domain.lower()}"
        password = _quick_password()
        difficulty, challenge = _INITIAL_DIFFICULTY, ""
        challenges: set[str] = set()
        for step in range(_MAX_STEP_UPS + 1):
            proof = None if self.token else _mailbox_proof(address, difficulty, challenge)
            result = self.create_account(address, password=password, pow=proof)
            if not isinstance(result, dict):
                raise ValueError("Invalid mailbox creation response")
            token = result.get("token")
            if not isinstance(token, str) or not token or any(c.isspace() for c in token) or token in challenges:
                raise ValueError("Invalid token in mailbox creation response")
            if result.get("status") != "retry":
                account_id = result.get("id")
                if not isinstance(account_id, str) or not account_id.strip() or result.get("address") != address:
                    raise ValueError("Invalid mailbox creation response")
                return QuickMailbox(id=account_id, address=address, password=password, token=token)

            # Only a step-up challenge confirms that the POST did not create a mailbox.
            required = result.get("required_difficulty")
            if (
                self.token or "id" in result or "address" in result
                or not isinstance(required, int) or not difficulty < required <= _MAX_DIFFICULTY
            ):
                raise ValueError("Invalid mailbox proof challenge")
            if step == _MAX_STEP_UPS:
                break
            challenge, difficulty = token, required
            challenges.add(challenge)
            self._sleep_fn(1.0)  # The challenge counts against the creation rate limit.
        raise ValueError("Mailbox proof challenge limit reached")

    def create_account(
        self,
        address: str,
        *,
        password: Optional[str] = None,
        auth_key: Optional[str] = None,
        pow: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create a password-protected personal mailbox (`POST /api/v2/accounts`)."""
        body: Dict[str, Any] = {"address": address}
        if password is not None:
            body["password"] = password
        if auth_key is not None:
            body["auth_key"] = auth_key
        if pow is not None:
            body["pow"] = dict(pow)
        return self._request_json("POST", "/accounts", json_body=body)

    def get_account(self, account_id: str) -> Dict[str, Any]:
        """Get a personal mailbox account (`GET /api/v2/accounts/{account_id}`)."""
        aid = urllib.parse.quote(account_id, safe="")
        return self._request_json("GET", f"/accounts/{aid}")

    def delete_account(self, account_id: str) -> None:
        """Delete a personal mailbox account (`DELETE /api/v2/accounts/{account_id}`)."""
        aid = urllib.parse.quote(account_id, safe="")
        self._request_raw("DELETE", f"/accounts/{aid}")

    def list_account_messages(
        self, account_id: str, *, page: int = 1
    ) -> Dict[str, Any]:
        """List messages in a personal mailbox (`GET /api/v2/accounts/{account_id}/messages`)."""
        return self._request_json(
            "GET",
            _messages_path(account_id),
            params={"page": page},
        )

    def get_account_message(
        self, account_id: str, message_id: str
    ) -> Dict[str, Any]:
        """Get a personal mailbox message (`GET /api/v2/accounts/{account_id}/messages/{message_id}`)."""
        return self._request_json("GET", _messages_path(account_id, message_id))

    def delete_account_message(self, account_id: str, message_id: str) -> None:
        """Delete a personal mailbox message (`DELETE /api/v2/accounts/{account_id}/messages/{message_id}`)."""
        self._request_raw("DELETE", _messages_path(account_id, message_id))

    def list_user_accounts(self, *, cursor: Optional[str] = None, q: Optional[str] = None) -> Dict[str, Any]:
        return self._request_json("GET", "/user/accounts", params={"cursor": cursor, "q": q})

    def get_account_message_source(self, account_id: str, message_id: str) -> bytes:
        raw, _ = self._request_raw("GET", _messages_path(account_id, message_id) + "/source")
        return raw

    def mark_account_message_read(self, account_id: str, message_id: str) -> None:
        self._request_raw("PUT", _messages_path(account_id, message_id) + "/read")

    def clear_account_messages(self, account_id: str) -> None:
        self._request_raw("DELETE", _messages_path(account_id))

    def download_account_attachment(self, account_id: str, message_id: str, index: int) -> bytes:
        if not isinstance(index, int) or index < 0:
            raise ValueError("invalid attachment index")
        path = _messages_path(account_id, message_id)
        raw, _ = self._request_raw("GET", f"{path}/attachments/{index}")
        return raw

    def wait_for_account_email(
        self, account_id: str, *, subject: str = "", sender: str = "",
        timeout: float = 30, poll_interval: float = 1.5,
    ) -> Optional[Dict[str, Any]]:
        """Poll the first page for a case-insensitive match. Return None on expiry."""
        if not math.isfinite(timeout) or timeout < 0 or not math.isfinite(poll_interval) or poll_interval <= 0:
            raise ValueError("invalid polling duration")
        deadline = time.monotonic() + timeout
        while True:
            page = self.list_account_messages(account_id)
            for msg in page["messages"]:
                address = msg.get("from") or msg.get("sender") or ""
                if (subject.casefold() in (msg.get("subject") or "").casefold()
                        and sender.casefold() in address.casefold()):
                    return msg
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self._sleep_fn(min(poll_interval, remaining))
            if time.monotonic() >= deadline:
                return None

    def get_user_me(self) -> Dict[str, Any]:
        """Fetch the authenticated user profile (`GET /api/v2/user/me`)."""
        return self._request_json("GET", "/user/me")

    def list_history_mailboxes(
        self,
        *,
        page_size: Optional[int] = None,
        cursor: Optional[str] = None,
        q: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List personal mailbox history (`GET /api/v2/history/mailboxes`)."""
        params: Dict[str, Any] = {}
        if page_size is not None:
            params["page_size"] = page_size
        if cursor is not None:
            params["cursor"] = cursor
        if q is not None:
            params["q"] = q
        return self._request_json(
            "GET",
            "/history/mailboxes",
            params=params or None,
        )

    def switch_history_mailbox(self, account_id: str) -> Dict[str, Any]:
        """Switch to a historical personal mailbox (`POST /api/v2/history/mailboxes/{account_id}/switch`)."""
        aid = urllib.parse.quote(account_id, safe="")
        return self._request_json("POST", f"/history/mailboxes/{aid}/switch")
