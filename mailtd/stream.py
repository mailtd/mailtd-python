from __future__ import annotations

import json
import math
from http.client import HTTPResponse, IncompleteRead
from threading import Event
from typing import TYPE_CHECKING, Any, Dict, Generator, Iterator, Optional, Tuple
from urllib.request import Request

from .errors import APIError

if TYPE_CHECKING:
    from .client import MailTD


def _events(response: HTTPResponse, cancel: Optional[Event]) -> Iterator[Tuple[str, Dict[str, Any]]]:
    event = "message"
    data = bytearray()
    while cancel is None or not cancel.is_set():
        line = response.readline(65537)
        if not line:
            return
        if len(line) + len(data) > 65536:
            raise ValueError("SSE frame too large")
        line = line.rstrip(b"\r\n")
        if not line:
            if data:
                payload = json.loads(data)
                if not isinstance(payload, dict):
                    raise ValueError("Invalid SSE payload")
                yield event, payload
            event = "message"
            data.clear()
        elif line.startswith(b"event:"):
            event = line[6:].strip().decode()
        elif line.startswith(b"data:"):
            data.extend(line[5:] + b"\n")


def subscribe(
    client: MailTD, path: str, domain: str, inbox: Optional[str],
    backfill: bool, cancel: Optional[Event],
) -> Generator[Dict[str, Any], None, None]:
    seen: Dict[str, None] = {}

    def remember(mid: str) -> bool:
        if not isinstance(mid, str) or not mid:
            raise ValueError("Missing SSE message id")
        if mid in seen:
            return False
        if len(seen) == 512:
            del seen[next(iter(seen))]
        seen[mid] = None
        return True

    connected = False
    for attempt in range(client.max_retries + 1):
        if cancel is not None and cancel.is_set():
            return
        request = Request(client._build_url(path))
        for key, value in {**client._headers(), "Accept": "text/event-stream"}.items():
            request.add_unredirected_header(key, value)
        failure: Exception = ConnectionError("SSE disconnected")
        delay, _ = client._compute_retry_delay({}, attempt)
        opening = True
        try:
            with client._open(request, client.timeout) as response:
                opening = False
                if response.headers.get_content_type() != "text/event-stream":
                    raise ValueError("Expected text/event-stream")
                if connected and backfill:
                    page = client.catchall.list_messages(domain, inbox, limit=50, sort="descending")
                    for msg in reversed(page.msgs):
                        if cancel is not None and cancel.is_set():
                            return
                        if remember(msg.id):
                            yield dict(id=msg.id, domain_id=msg.domain_id, local_part=msg.to,
                                       sender=msg.sender, subject=msg.subject, raw_size=msg.raw_size, tags=msg.tags)
                connected = True
                for event, data in _events(response, cancel):
                    if cancel is not None and cancel.is_set():
                        return
                    if event == "reconnect":
                        hint = data.get("retry_ms")
                        if isinstance(hint, (float, int)) and math.isfinite(hint) and hint >= 0:
                            delay = hint / 1000
                        break
                    if event in ("error", "quota_exceeded"):
                        raise APIError(200, data.get("error", event), data.get("message", event))
                    if event == "message" and remember(data.get("id", "")):
                        yield data
        except APIError as exc:
            if not opening or exc.status not in (429, 503):
                raise
            delay, exc.retry_after = client._compute_retry_delay(exc.headers, attempt)
            failure = exc
        except (OSError, IncompleteRead) as exc:
            failure = exc
        if cancel is not None and cancel.is_set():
            return
        if attempt >= client.max_retries:
            raise failure
        delay = min(delay, client._max_backoff)
        if cancel is None:
            client._sleep_fn(delay)
        elif cancel.wait(delay):
            return
