from __future__ import annotations

import json
from typing import Any, Dict, Mapping, Optional


class APIError(Exception):
    """Unified Mail.td API v2 error parsed from HTTP error responses."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        request_id: Optional[str] = None,
        details: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        retry_after: Optional[float] = None,
    ) -> None:
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id
        self.details = details
        self.headers = headers or {}
        self.retry_after = retry_after
        req_part = f" (request_id={request_id})" if request_id else ""
        super().__init__(f"[HTTP {status}] {code}: {message}{req_part}")


def _header_get(headers: Mapping[str, str], name: str) -> Optional[str]:
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v
    return None


def parse_error_response(
    status: int,
    body: bytes,
    headers: Mapping[str, str],
    retry_after: Optional[float] = None,
) -> APIError:
    """Parse a Mail.td API v2 or legacy mailbox error response."""
    header_dict = {k: v for k, v in headers.items()}
    request_id = _header_get(header_dict, "x-request-id")
    code = f"http_{status}"
    message = f"HTTP {status}"
    details: Optional[Any] = None

    if body:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            text = body.decode("utf-8", errors="replace").strip()
            if text:
                message = text
        else:
            if isinstance(payload, dict):
                raw_code = payload.get("error") or payload.get("code")
                if isinstance(raw_code, str) and raw_code:
                    code = raw_code
                raw_msg = payload.get("message")
                if isinstance(raw_msg, str) and raw_msg:
                    message = raw_msg
                elif code != f"http_{status}":
                    message = code
                raw_req_id = payload.get("request_id")
                if isinstance(raw_req_id, str) and raw_req_id:
                    request_id = raw_req_id
                if "details" in payload:
                    details = payload.get("details")

    return APIError(
        status=status,
        code=code,
        message=message,
        request_id=request_id,
        details=details,
        headers=header_dict,
        retry_after=retry_after,
    )
