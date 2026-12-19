from __future__ import annotations

import math
import re
from threading import Event
from typing import (
    TYPE_CHECKING,
    Any,
    Dict,
    Generator,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    Union,
)
from urllib.parse import quote

from .stream import subscribe
from .types import (
    BillingPlan,
    CreateTokenResult,
    DeleteMessagesResult,
    Domain,
    DomainDeleteResult,
    DomainList,
    DomainVerifyResult,
    InboundEndpoint,
    InboundEndpointSecret,
    InboxList,
    InjectMessageResult,
    LoadTestStatus,
    MessageAttachments,
    MessageDetail,
    MessageHeaders,
    MessageLinks,
    MessageSmtpLog,
    MessageSummary,
    Rule,
    RuleAction,
    RuleCondition,
    RuleDeliveryLogEntry,
    StartLoadTestResult,
    StopLoadTestResult,
    SwitchDomainModeResult,
    TeamMember,
    TeamsOverview,
    TeamStats,
    TestWebhookResult,
    TokenInfo,
    UnifiedWebhook,
    UnifiedWebhookList,
    WebhookDelivery,
    WebhookSecretResult,
)

if TYPE_CHECKING:
    from .client import MailTD


_UNSET: Any = object()


def _enc_segment(value: str, *, safe: str = "") -> str:
    return quote(value, safe=safe)


def _parse_wait_seconds(wait: Optional[Union[str, int, float]]) -> Optional[float]:
    if wait is None:
        return None
    if isinstance(wait, bool):
        raise ValueError(f"invalid wait duration: {wait!r}")
    if isinstance(wait, (int, float)):
        secs = float(wait)
        if not math.isfinite(secs) or secs < 0:
            raise ValueError(f"invalid wait duration: {wait!r}")
        return secs
    if isinstance(wait, str):
        raw = wait.strip().lower()
        if not raw:
            raise ValueError(f"invalid wait duration: {wait!r}")
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|s|m|h)?", raw)
        if not m:
            raise ValueError(f"invalid wait duration: {wait!r}")
        amount = float(m.group(1))
        unit = m.group(2) or "s"
        if unit == "ms":
            return amount / 1000.0
        if unit == "s":
            return amount
        if unit == "m":
            return amount * 60.0
        if unit == "h":
            return amount * 3600.0
    raise ValueError(f"invalid wait duration: {wait!r}")


def _format_wait_param(wait: Union[str, int, float]) -> str:
    if isinstance(wait, bool):
        raise ValueError(f"invalid wait duration: {wait!r}")
    if isinstance(wait, int):
        if wait < 0:
            raise ValueError(f"invalid wait duration: {wait!r}")
        return f"{wait}s"
    if isinstance(wait, float):
        if not math.isfinite(wait) or wait < 0:
            raise ValueError(f"invalid wait duration: {wait!r}")
        return f"{math.ceil(wait)}s"
    if isinstance(wait, str):
        _parse_wait_seconds(wait)
        return wait.strip()
    raise ValueError(f"invalid wait duration: {wait!r}")


def _normalize_condition(cond: Union[RuleCondition, Mapping[str, Any]]) -> Dict[str, Any]:
    if isinstance(cond, RuleCondition):
        return cond.to_dict()
    return dict(cond)


def _normalize_action(act: Union[RuleAction, Mapping[str, Any]]) -> Dict[str, Any]:
    if isinstance(act, RuleAction):
        return act.to_dict()
    return dict(act)


class CatchAllNamespace:
    """Email Testing & Private Inboxes API v2 namespace (`client.catchall`)."""

    def __init__(self, client: MailTD) -> None:
        self._client = client

    # ── Domains (NO activate endpoint) ───────────────────────────────────────

    def list_domains(self) -> DomainList:
        data = self._client._request_json("GET", "/domains")
        return DomainList.from_dict(data)

    def create_domain(self, domain: str) -> Domain:
        data = self._client._request_json(
            "POST",
            "/domains",
            json_body={"domain": domain},
        )
        return Domain.from_dict(data)

    def get_domain(self, domain: str) -> Domain:
        data = self._client._request_json(
            "GET",
            f"/domains/{_enc_segment(domain)}",
        )
        return Domain.from_dict(data)

    def verify_domain(self, domain: str) -> DomainVerifyResult:
        data = self._client._request_json(
            "POST",
            f"/domains/{_enc_segment(domain)}/verify",
        )
        return DomainVerifyResult.from_dict(data)

    def switch_domain_mode(
        self, domain: str, target_mode: str
    ) -> SwitchDomainModeResult:
        """Switch a verified custom domain between ``"catchall"`` and ``"mailbox"`` routing modes."""
        data = self._client._request_json(
            "POST",
            f"/domains/{_enc_segment(domain)}/switch-mode",
            json_body={"target_mode": target_mode},
        )
        return SwitchDomainModeResult.from_dict(data)

    def delete_domain(self, domain: str) -> DomainDeleteResult:
        data = self._client._request_json(
            "DELETE",
            f"/domains/{_enc_segment(domain)}",
        )
        return DomainDeleteResult.from_dict(data)

    # ── Inboxes & Messages ───────────────────────────────────────────────────

    def _message_base_path(
        self, domain: str, message_id: str, inbox: Optional[str] = None
    ) -> str:
        dom = _enc_segment(domain)
        mid = _enc_segment(message_id)
        if inbox is not None:
            return f"/domains/{dom}/inboxes/{_enc_segment(inbox, safe='*')}/messages/{mid}"
        return f"/domains/{dom}/messages/{mid}"

    def list_messages(
        self,
        domain: str,
        inbox: Optional[str] = None,
        *,
        skip: Optional[int] = None,
        cursor: Optional[str] = None,
        limit: Optional[int] = None,
        sort: Optional[str] = None,
        decode_subject: Optional[bool] = None,
        full: Optional[bool] = None,
        wait: Optional[Union[str, int, float]] = None,
        delete: Optional[str] = None,
        tag: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> InboxList:
        dom = _enc_segment(domain)
        if inbox is not None:
            path = f"/domains/{dom}/inboxes/{_enc_segment(inbox, safe='*')}"
        else:
            path = f"/domains/{dom}/inboxes"

        params: Dict[str, Any] = {}
        if skip is not None:
            params["skip"] = skip
        if cursor is not None:
            params["cursor"] = cursor
        if limit is not None:
            params["limit"] = limit
        if sort is not None:
            params["sort"] = sort
        if decode_subject is not None:
            params["decode_subject"] = "true" if decode_subject else "false"
        if full is not None:
            params["full"] = "true" if full else "false"
        wait_secs: Optional[float] = None
        if wait is not None:
            wait_secs = _parse_wait_seconds(wait)
            params["wait"] = _format_wait_param(wait)
        if delete is not None:
            params["delete"] = delete
        if tag is not None:
            params["tag"] = tag

        effective_timeout = timeout
        if effective_timeout is None and wait_secs is not None:
            effective_timeout = max(self._client.timeout, wait_secs + 10.0)

        data = self._client._request_json(
            "GET",
            path,
            params=params or None,
            timeout=effective_timeout,
        )
        return InboxList.from_dict(data)

    def stream_messages(
        self, domain: str, inbox: Optional[str] = None, *,
        backfill: bool = False, cancel: Optional[Event] = None,
    ) -> Generator[Dict[str, Any], None, None]:
        """Subscribe to private SSE. Close the generator on early exit."""
        path = f"/domains/{_enc_segment(domain)}/stream"
        if inbox:
            path += "/" + _enc_segment(inbox, safe="*")
        return subscribe(self._client, path, domain, inbox, backfill, cancel)

    def iter_messages(
        self,
        domain: str,
        inbox: Optional[str] = None,
        *,
        limit: int = 50,
        sort: Optional[str] = None,
        decode_subject: Optional[bool] = None,
        full: Optional[bool] = None,
        tag: Optional[str] = None,
    ) -> Iterator[MessageSummary]:
        """Iterate across all messages using `next_cursor` keyset pagination."""
        cursor: Optional[str] = None
        seen_cursors: set[str] = set()
        while True:
            page = self.list_messages(
                domain,
                inbox,
                cursor=cursor,
                limit=limit,
                sort=sort,
                decode_subject=decode_subject,
                full=full,
                tag=tag,
            )
            for msg in page.msgs:
                yield msg
            next_cursor = page.next_cursor
            if not next_cursor or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor

    def wait_for_email(
        self,
        domain: str,
        inbox: Optional[str] = None,
        *,
        wait: Union[str, int, float] = "30s",
        limit: Optional[int] = None,
        sort: Optional[str] = None,
        decode_subject: Optional[bool] = None,
        full: Optional[bool] = None,
        delete: Optional[str] = None,
        tag: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> InboxList:
        """Long-poll an inbox (or all inboxes across a domain) with `?wait=`."""
        return self.list_messages(
            domain,
            inbox,
            limit=limit,
            sort=sort,
            decode_subject=decode_subject,
            full=full,
            wait=wait,
            delete=delete,
            tag=tag,
            timeout=timeout,
        )

    def inject_email(
        self,
        domain: str,
        inbox: str,
        payload: Union[Mapping[str, Any], str, bytes],
    ) -> InjectMessageResult:
        """Inject a message via JSON dict (`application/json`) or raw `message/rfc822`."""
        path = f"/domains/{_enc_segment(domain)}/inboxes/{_enc_segment(inbox, safe='*')}"
        if isinstance(payload, Mapping):
            data = self._client._request_json(
                "POST",
                path,
                json_body=dict(payload),
            )
        elif isinstance(payload, str):
            data = self._client._request_json(
                "POST",
                path,
                raw_body=payload.encode("utf-8"),
                content_type="message/rfc822",
            )
        elif isinstance(payload, (bytes, bytearray)):
            data = self._client._request_json(
                "POST",
                path,
                raw_body=bytes(payload),
                content_type="message/rfc822",
            )
        else:
            raise TypeError(
                "payload must be a mapping (JSON) or str/bytes (message/rfc822)"
            )
        return InjectMessageResult.from_dict(data)

    def get_message(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
        *,
        delete: Optional[str] = None,
    ) -> MessageDetail:
        path = self._message_base_path(domain, message_id, inbox)
        params = {"delete": delete} if delete is not None else None
        data = self._client._request_json("GET", path, params=params)
        return MessageDetail.from_dict(data)

    def get_headers(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
    ) -> MessageHeaders:
        path = f"{self._message_base_path(domain, message_id, inbox)}/headers"
        data = self._client._request_json("GET", path)
        return MessageHeaders.from_dict(data)

    def get_links(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
    ) -> MessageLinks:
        path = f"{self._message_base_path(domain, message_id, inbox)}/links"
        data = self._client._request_json("GET", path)
        return MessageLinks.from_dict(data)

    def get_links_full(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
    ) -> MessageLinks:
        path = f"{self._message_base_path(domain, message_id, inbox)}/linksfull"
        data = self._client._request_json("GET", path)
        return MessageLinks.from_dict(data)

    def get_smtp_log(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
    ) -> MessageSmtpLog:
        path = f"{self._message_base_path(domain, message_id, inbox)}/smtplog"
        data = self._client._request_json("GET", path)
        return MessageSmtpLog.from_dict(data)

    def get_text(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
    ) -> str:
        path = f"{self._message_base_path(domain, message_id, inbox)}/text"
        raw, _ = self._client._request_raw("GET", path)
        return raw.decode("utf-8", errors="replace")

    def get_text_plain(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
    ) -> str:
        path = f"{self._message_base_path(domain, message_id, inbox)}/textplain"
        raw, _ = self._client._request_raw("GET", path)
        return raw.decode("utf-8", errors="replace")

    def get_text_html(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
    ) -> str:
        path = f"{self._message_base_path(domain, message_id, inbox)}/texthtml"
        raw, _ = self._client._request_raw("GET", path)
        return raw.decode("utf-8", errors="replace")

    def get_raw(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
    ) -> bytes:
        path = f"{self._message_base_path(domain, message_id, inbox)}/raw"
        raw, _ = self._client._request_raw("GET", path)
        return raw

    def list_attachments(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
    ) -> MessageAttachments:
        path = f"{self._message_base_path(domain, message_id, inbox)}/attachments"
        data = self._client._request_json("GET", path)
        return MessageAttachments.from_dict(data)

    def download_attachment(
        self,
        domain: str,
        message_id: str,
        att_id: str,
        inbox: Optional[str] = None,
    ) -> bytes:
        path = (
            f"{self._message_base_path(domain, message_id, inbox)}"
            f"/attachments/{_enc_segment(att_id)}"
        )
        raw, _ = self._client._request_raw("GET", path)
        return raw

    def delete_message(
        self,
        domain: str,
        message_id: str,
        inbox: Optional[str] = None,
    ) -> DeleteMessagesResult:
        path = self._message_base_path(domain, message_id, inbox)
        data = self._client._request_json("DELETE", path)
        return DeleteMessagesResult.from_dict(data)

    def delete_inbox(self, domain: str, inbox: str) -> DeleteMessagesResult:
        path = f"/domains/{_enc_segment(domain)}/inboxes/{_enc_segment(inbox, safe='*')}"
        data = self._client._request_json("DELETE", path)
        return DeleteMessagesResult.from_dict(data)

    def delete_all_inboxes(self, domain: str) -> DeleteMessagesResult:
        path = f"/domains/{_enc_segment(domain)}/inboxes"
        data = self._client._request_json("DELETE", path)
        return DeleteMessagesResult.from_dict(data)

    # ── Routing Rules ────────────────────────────────────────────────────────

    def list_rules(self, domain: str) -> List[Rule]:
        data = self._client._request_json(
            "GET",
            f"/domains/{_enc_segment(domain)}/rules",
        )
        return [Rule.from_dict(r) for r in (data.get("rules") or [])]

    def get_rule(self, domain: str, rule_id: str) -> Rule:
        data = self._client._request_json(
            "GET",
            f"/domains/{_enc_segment(domain)}/rules/{_enc_segment(rule_id)}",
        )
        return Rule.from_dict(data)

    def create_rule(
        self,
        domain: str,
        name: str,
        match_type: str,
        actions: Sequence[Union[RuleAction, Mapping[str, Any]]],
        *,
        priority: int = 100,
        enabled: bool = True,
        conditions: Optional[Sequence[Union[RuleCondition, Mapping[str, Any]]]] = None,
    ) -> Rule:
        body: Dict[str, Any] = {
            "name": name,
            "priority": priority,
            "enabled": enabled,
            "match_type": match_type,
            "conditions": [_normalize_condition(c) for c in (conditions or [])],
            "actions": [_normalize_action(a) for a in actions],
        }
        data = self._client._request_json(
            "POST",
            f"/domains/{_enc_segment(domain)}/rules",
            json_body=body,
        )
        return Rule.from_dict(data)

    def update_rule(
        self,
        domain: str,
        rule_id: str,
        *,
        name: Optional[str] = None,
        priority: Optional[int] = None,
        enabled: Optional[bool] = None,
        match_type: Optional[str] = None,
        conditions: Optional[Sequence[Union[RuleCondition, Mapping[str, Any]]]] = None,
        actions: Optional[Sequence[Union[RuleAction, Mapping[str, Any]]]] = None,
    ) -> Rule:
        body: Dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if priority is not None:
            body["priority"] = priority
        if enabled is not None:
            body["enabled"] = enabled
        if match_type is not None:
            body["match_type"] = match_type
        if conditions is not None:
            body["conditions"] = [_normalize_condition(c) for c in conditions]
        if actions is not None:
            body["actions"] = [_normalize_action(a) for a in actions]
        data = self._client._request_json(
            "PUT",
            f"/domains/{_enc_segment(domain)}/rules/{_enc_segment(rule_id)}",
            json_body=body,
        )
        return Rule.from_dict(data)

    def delete_rule(self, domain: str, rule_id: str) -> None:
        self._client._request_raw(
            "DELETE",
            f"/domains/{_enc_segment(domain)}/rules/{_enc_segment(rule_id)}",
        )

    def enable_rule(self, domain: str, rule_id: str) -> Rule:
        data = self._client._request_json(
            "POST",
            f"/domains/{_enc_segment(domain)}/rules/{_enc_segment(rule_id)}/enable",
        )
        return Rule.from_dict(data)

    def disable_rule(self, domain: str, rule_id: str) -> Rule:
        data = self._client._request_json(
            "POST",
            f"/domains/{_enc_segment(domain)}/rules/{_enc_segment(rule_id)}/disable",
        )
        return Rule.from_dict(data)

    def list_rule_deliveries(
        self, domain: str, rule_id: str
    ) -> List[RuleDeliveryLogEntry]:
        data = self._client._request_json(
            "GET",
            f"/domains/{_enc_segment(domain)}/rules/{_enc_segment(rule_id)}/deliveries",
        )
        return [
            RuleDeliveryLogEntry.from_dict(entry)
            for entry in (data.get("deliveries") or [])
        ]

    # ── Inbound Webhooks ─────────────────────────────────────────────────────

    def list_inbound_endpoints(self) -> List[InboundEndpoint]:
        data = self._client._request_json("GET", "/inbound-endpoints")
        return [InboundEndpoint.from_dict(e) for e in (data.get("endpoints") or [])]

    def get_inbound_endpoint(self, endpoint_id: str) -> InboundEndpoint:
        data = self._client._request_json(
            "GET",
            f"/inbound-endpoints/{_enc_segment(endpoint_id)}",
        )
        return InboundEndpoint.from_dict(data)

    def create_inbound_endpoint(
        self,
        domain_id: int,
        name: Optional[str] = None,
        hmac_provider: str = "none",
        signing_secret: Optional[str] = None,
    ) -> InboundEndpointSecret:
        """Create a private inbound webhook endpoint.

        ``hmac_provider`` accepts ``"none"`` (default) or ``"generic"``.
        ``name`` is optional (defaults to ``"Inbound Webhook"`` on the server).
        ``signing_secret`` is optional (16..=256 bytes) and only allowed when
        ``hmac_provider == "generic"``.
        """
        payload: Dict[str, Any] = {
            "domain_id": domain_id,
            "hmac_provider": hmac_provider,
        }
        if name is not None:
            payload["name"] = name
        if signing_secret is not None:
            payload["signing_secret"] = signing_secret
        data = self._client._request_json(
            "POST",
            "/inbound-endpoints",
            json_body=payload,
        )
        return InboundEndpointSecret.from_dict(data)

    def rotate_inbound_endpoint(
        self,
        endpoint_id: str,
        signing_secret: Optional[str] = None,
    ) -> InboundEndpointSecret:
        """Rotate the HMAC signing secret for a ``generic`` inbound endpoint."""
        payload = {"signing_secret": signing_secret} if signing_secret is not None else None
        data = self._client._request_json(
            "POST",
            f"/inbound-endpoints/{_enc_segment(endpoint_id)}/rotate",
            json_body=payload,
        )
        return InboundEndpointSecret.from_dict(data)

    def delete_inbound_endpoint(self, endpoint_id: str) -> None:
        self._client._request_raw(
            "DELETE",
            f"/inbound-endpoints/{_enc_segment(endpoint_id)}",
        )

    # ── Unified Tokens (delegated compat aliases) ────────────────────────────

    def list_tokens(self) -> List[TokenInfo]:
        return self._client.tokens.list()

    def get_token(self, token_id: str) -> TokenInfo:
        return self._client.tokens.get(token_id)

    def create_token(
        self,
        name: str,
        *,
        access_mode: Optional[str] = None,
        scope: Optional[str] = None,
    ) -> CreateTokenResult:
        return self._client.tokens.create(
            name,
            access_mode=access_mode,
            scope=scope,
        )

    def delete_token(self, token_id: str) -> None:
        self._client.tokens.delete(token_id)

    # ── Teams, Billing, Stats & Load Testing ─────────────────────────────────

    def list_teams(self) -> TeamsOverview:
        data = self._client._request_json("GET", "/teams")
        return TeamsOverview.from_dict(data)

    def list_members(self) -> List[TeamMember]:
        data = self._client._request_json("GET", "/team/members")
        return [TeamMember.from_dict(m) for m in (data.get("members") or [])]

    def invite_member(self, email: str, role: str) -> TeamMember:
        data = self._client._request_json(
            "POST",
            "/team/members",
            json_body={"email": email, "role": role},
        )
        return TeamMember.from_dict(data)

    def update_member_role(self, member_id: str, role: str) -> TeamMember:
        data = self._client._request_json(
            "PATCH",
            f"/team/members/{_enc_segment(member_id)}",
            json_body={"role": role},
        )
        return TeamMember.from_dict(data)

    def remove_member(self, member_id: str) -> None:
        self._client._request_raw(
            "DELETE",
            f"/team/members/{_enc_segment(member_id)}",
        )

    def get_billing_plan(self) -> BillingPlan:
        data = self._client._request_json("GET", "/billing/plan")
        return BillingPlan.from_dict(data)

    def get_team_stats(self, days: Optional[int] = None) -> TeamStats:
        params = {"days": days} if days is not None else None
        data = self._client._request_json("GET", "/team/stats", params=params)
        return TeamStats.from_dict(data)

    def start_load_test(
        self, domain: str, duration_minutes: int
    ) -> StartLoadTestResult:
        data = self._client._request_json(
            "POST",
            f"/domains/{_enc_segment(domain)}/load-test/start",
            json_body={"duration_minutes": int(duration_minutes)},
        )
        return StartLoadTestResult.from_dict(data)

    def get_load_test_status(self, domain: str) -> LoadTestStatus:
        data = self._client._request_json(
            "GET",
            f"/domains/{_enc_segment(domain)}/load-test/status",
        )
        return LoadTestStatus.from_dict(data)

    def stop_load_test(self, domain: str, session_id: Optional[str] = None) -> StopLoadTestResult:
        data = self._client._request_json(
            "POST",
            f"/domains/{_enc_segment(domain)}/load-test/stop",
            params={"session_id": session_id} if session_id else None,
        )
        return StopLoadTestResult.from_dict(data)


class TokensNamespace:
    """Unified API tokens namespace (`/api/v2/tokens*`)."""

    def __init__(self, client: MailTD) -> None:
        self._client = client

    def list(self) -> List[TokenInfo]:
        data = self._client._request_json("GET", "/tokens")
        return [TokenInfo.from_dict(t) for t in (data.get("tokens") or [])]

    def get(self, token_id: str) -> TokenInfo:
        data = self._client._request_json("GET", f"/tokens/{_enc_segment(token_id)}")
        return TokenInfo.from_dict(data)

    def create(
        self,
        name: str,
        *,
        access_mode: Optional[str] = None,
        scope: Optional[str] = None,
    ) -> CreateTokenResult:
        body: Dict[str, Any] = {"name": name}
        if access_mode is not None:
            body["access_mode"] = access_mode
        if scope is not None:
            if access_mode == "personal_full" or scope not in ("read", "write", "admin"):
                raise ValueError("scope requires catchall_scoped and read, write or admin")
            body["scope"] = scope
        data = self._client._request_json("POST", "/tokens", json_body=body)
        return CreateTokenResult.from_dict(data)

    def delete(self, token_id: str) -> None:
        self._client._request_raw("DELETE", f"/tokens/{_enc_segment(token_id)}")


class WebhooksNamespace:
    """Unified outbound webhooks namespace (`/api/v2/webhooks*`)."""

    def __init__(self, client: MailTD) -> None:
        self._client = client

    def list(self) -> UnifiedWebhookList:
        data = self._client._request_json("GET", "/webhooks")
        return UnifiedWebhookList.from_dict(data)

    def get(self, webhook_id: str) -> UnifiedWebhook:
        data = self._client._request_json(
            "GET", f"/webhooks/{_enc_segment(webhook_id)}"
        )
        return UnifiedWebhook.from_dict(data)

    def create(
        self,
        scope: str,
        url: str,
        *,
        kind: Optional[str] = None,
        name: Optional[str] = None,
        events: Optional[Sequence[str]] = None,
        domain_id: Optional[int] = None,
        subscribe_all: Optional[bool] = None,
    ) -> WebhookSecretResult:
        body: Dict[str, Any] = {"scope": scope, "url": url}
        if kind is not None:
            body["kind"] = kind
        if name is not None:
            body["name"] = name
        if events is not None:
            body["events"] = list(events)
        if domain_id is not None:
            body["domain_id"] = int(domain_id)
        if subscribe_all is not None:
            body["subscribe_all"] = bool(subscribe_all)
        data = self._client._request_json("POST", "/webhooks", json_body=body)
        return WebhookSecretResult.from_dict(data)

    def update(
        self,
        webhook_id: str,
        *,
        name: Optional[str] = None,
        url: Optional[str] = None,
        domain_id: Union[Optional[int], object] = _UNSET,
        subscribe_all: Optional[bool] = None,
        enabled: Optional[bool] = None,
    ) -> UnifiedWebhook:
        body: Dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if url is not None:
            body["url"] = url
        if domain_id is not _UNSET:
            body["domain_id"] = int(domain_id) if domain_id is not None else None
        if subscribe_all is not None:
            body["subscribe_all"] = bool(subscribe_all)
        if enabled is not None:
            body["enabled"] = bool(enabled)
        data = self._client._request_json(
            "PUT",
            f"/webhooks/{_enc_segment(webhook_id)}",
            json_body=body,
        )
        return UnifiedWebhook.from_dict(data)

    def delete(self, webhook_id: str) -> None:
        self._client._request_raw("DELETE", f"/webhooks/{_enc_segment(webhook_id)}")

    def rotate(self, webhook_id: str) -> WebhookSecretResult:
        data = self._client._request_json(
            "POST", f"/webhooks/{_enc_segment(webhook_id)}/rotate"
        )
        return WebhookSecretResult.from_dict(data)

    def enable(self, webhook_id: str) -> UnifiedWebhook:
        data = self._client._request_json(
            "POST", f"/webhooks/{_enc_segment(webhook_id)}/enable"
        )
        return UnifiedWebhook.from_dict(data)

    def disable(self, webhook_id: str) -> UnifiedWebhook:
        data = self._client._request_json(
            "POST", f"/webhooks/{_enc_segment(webhook_id)}/disable"
        )
        return UnifiedWebhook.from_dict(data)

    def list_deliveries(self, webhook_id: str) -> List[WebhookDelivery]:
        data = self._client._request_json(
            "GET", f"/webhooks/{_enc_segment(webhook_id)}/deliveries"
        )
        return [
            WebhookDelivery.from_dict(entry)
            for entry in (data.get("deliveries") or [])
        ]

    def test(self, webhook_id: str) -> TestWebhookResult:
        data = self._client._request_json(
            "POST", f"/webhooks/{_enc_segment(webhook_id)}/test"
        )
        return TestWebhookResult.from_dict(data)
