from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Mapping, Optional, Union

HmacProvider = Literal["none", "generic"]


@dataclass(frozen=True)
class QuickMailbox:
    """New mailbox credentials. Store the password before leaving this session."""

    id: str
    address: str
    token: str = field(repr=False)
    password: str = field(repr=False)


# ── Domains ──────────────────────────────────────────────────────────────────


@dataclass
class MailboxDomain:
    """A personal mailbox domain, excluding DNS verification credentials."""

    domain: str
    id: Optional[str] = None
    default: bool = False
    pro_only: bool = False
    sort_order: int = 0
    custom: bool = False


@dataclass
class DomainDnsRecord:
    type: str
    host: str
    value: str
    priority: Optional[int] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DomainDnsRecord:
        return cls(
            type=str(data["type"]),
            host=str(data["host"]),
            value=str(data["value"]),
            priority=(
                int(data["priority"])
                if data.get("priority") is not None
                else None
            ),
        )


@dataclass
class Domain:
    domain_id: int
    domain: str
    status: str
    is_hosted_subdomain: bool
    created_at: str
    verified_at: Optional[str] = None
    verify_token: Optional[str] = None
    dns_records: List[DomainDnsRecord] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Domain:
        return cls(
            domain_id=int(data["domain_id"]),
            domain=str(data["domain"]),
            status=str(data["status"]),
            is_hosted_subdomain=bool(data["is_hosted_subdomain"]),
            created_at=str(data["created_at"]),
            verified_at=data.get("verified_at"),
            verify_token=data.get("verify_token"),
            dns_records=[
                DomainDnsRecord.from_dict(r)
                for r in (data.get("dns_records") or [])
            ],
        )


@dataclass
class SwitchDomainModeResult:
    domain: str
    mode: str
    status: str
    domain_id: Optional[int] = None
    track1_domain_id: Optional[str] = None
    deleted_messages: Optional[int] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SwitchDomainModeResult:
        return cls(
            domain=str(data["domain"]),
            mode=str(data["mode"]),
            status=str(data["status"]),
            domain_id=(
                int(data["domain_id"])
                if data.get("domain_id") is not None
                else None
            ),
            track1_domain_id=(
                str(data["track1_domain_id"])
                if data.get("track1_domain_id") is not None
                else None
            ),
            deleted_messages=(
                int(data["deleted_messages"])
                if data.get("deleted_messages") is not None
                else None
            ),
        )


@dataclass
class DomainList:
    domains: List[Domain]
    max_custom_domains: int
    custom_domains_used: int

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DomainList:
        return cls(
            domains=[Domain.from_dict(d) for d in data.get("domains", [])],
            max_custom_domains=int(data.get("max_custom_domains", 0)),
            custom_domains_used=int(data.get("custom_domains_used", 0)),
        )


@dataclass
class DomainVerifyResult:
    domain: Domain
    mx_verified: bool
    txt_verified: bool

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DomainVerifyResult:
        return cls(
            domain=Domain.from_dict(data["domain"]),
            mx_verified=bool(data["mx_verified"]),
            txt_verified=bool(data["txt_verified"]),
        )


@dataclass
class DomainDeleteResult:
    domain: str
    status: str
    deleted_messages: int
    async_reap_scheduled: bool

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DomainDeleteResult:
        return cls(
            domain=str(data["domain"]),
            status=str(data["status"]),
            deleted_messages=int(data.get("deleted_messages", 0)),
            async_reap_scheduled=bool(data.get("async_reap_scheduled", False)),
        )


# ── Inboxes & Messages ───────────────────────────────────────────────────────


@dataclass
class AttachmentManifestEntry:
    att_id: str
    filename: str
    content_type: str
    content_disposition: str
    decoded_size: int
    part_body_offset: Optional[int] = None
    part_body_len: Optional[int] = None
    transfer_encoding: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AttachmentManifestEntry:
        return cls(
            att_id=str(data["att_id"]),
            filename=str(data["filename"]),
            content_type=str(data["content_type"]),
            content_disposition=str(data["content_disposition"]),
            decoded_size=int(data["decoded_size"]),
            part_body_offset=(
                int(data["part_body_offset"])
                if data.get("part_body_offset") is not None
                else None
            ),
            part_body_len=(
                int(data["part_body_len"])
                if data.get("part_body_len") is not None
                else None
            ),
            transfer_encoding=data.get("transfer_encoding"),
        )


@dataclass
class MessageSummary:
    id: str
    domain_id: int
    domain: str
    to: str
    sender: str
    subject: str
    raw_size: int
    time: str
    tags: List[str] = field(default_factory=list)
    text_plain: Optional[str] = None
    text_html: Optional[str] = None

    @property
    def from_address(self) -> str:
        return self.sender

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MessageSummary:
        return cls(
            id=str(data["id"]),
            domain_id=int(data["domain_id"]),
            domain=str(data["domain"]),
            to=str(data["to"]),
            sender=str(data.get("from", "")),
            subject=str(data.get("subject", "")),
            raw_size=int(data.get("raw_size", 0)),
            time=str(data["time"]),
            tags=list(data.get("tags") or []),
            text_plain=data.get("text_plain"),
            text_html=data.get("text_html"),
        )


@dataclass
class MessageDetail:
    id: str
    domain_id: int
    domain: str
    to: str
    sender: str
    subject: str
    raw_size: int
    time: str
    headers: Dict[str, Any] = field(default_factory=dict)
    text_plain: Optional[str] = None
    text_html: Optional[str] = None
    attachments: List[AttachmentManifestEntry] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)

    @property
    def from_address(self) -> str:
        return self.sender

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MessageDetail:
        return cls(
            id=str(data["id"]),
            domain_id=int(data["domain_id"]),
            domain=str(data["domain"]),
            to=str(data["to"]),
            sender=str(data.get("from", "")),
            subject=str(data.get("subject", "")),
            raw_size=int(data.get("raw_size", 0)),
            time=str(data["time"]),
            headers=dict(data.get("headers") or {}),
            text_plain=data.get("text_plain"),
            text_html=data.get("text_html"),
            attachments=[
                AttachmentManifestEntry.from_dict(a)
                for a in (data.get("attachments") or [])
            ],
            tags=list(data.get("tags") or []),
        )


@dataclass
class InboxList:
    domain: str
    to: str
    msgs: List[MessageSummary]
    next_cursor: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> InboxList:
        return cls(
            domain=str(data["domain"]),
            to=str(data["to"]),
            msgs=[MessageSummary.from_dict(m) for m in (data.get("msgs") or [])],
            next_cursor=data.get("next_cursor"),
        )


@dataclass
class MessageHeaders:
    id: str
    headers: Dict[str, Any]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MessageHeaders:
        return cls(
            id=str(data.get("id", "")),
            headers=dict(data.get("headers") or {}),
        )


@dataclass
class MessageLinks:
    id: str
    links: List[Any]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MessageLinks:
        return cls(
            id=str(data.get("id", "")),
            links=list(data.get("links") or []),
        )


@dataclass
class MessageSmtpLog:
    id: str
    smtplog: List[str]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MessageSmtpLog:
        return cls(
            id=str(data.get("id", "")),
            smtplog=[str(line) for line in (data.get("smtplog") or [])],
        )


@dataclass
class MessageAttachments:
    id: str
    attachments: List[AttachmentManifestEntry]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MessageAttachments:
        return cls(
            id=str(data.get("id", "")),
            attachments=[
                AttachmentManifestEntry.from_dict(a)
                for a in (data.get("attachments") or [])
            ],
        )


@dataclass
class DeleteMessagesResult:
    status: str
    count: int

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DeleteMessagesResult:
        return cls(
            status=str(data["status"]),
            count=int(data.get("count", 0)),
        )


@dataclass
class InjectMessageResult:
    status: Optional[str]
    id: Optional[str]
    domain: Optional[str]
    to: Optional[str]
    dropped: bool = False

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> InjectMessageResult:
        if data.get("dropped") is True:
            return cls(data.get("status"), None, data.get("domain"), data.get("to"), dropped=True)
        return cls(
            status=str(data["status"]),
            id=str(data["id"]),
            domain=str(data["domain"]),
            to=str(data["to"]),
        )


# ── Routing Rules ────────────────────────────────────────────────────────────


@dataclass
class RuleCondition:
    field: str
    operation: str
    value: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "field": self.field,
            "operation": self.operation,
            "value": self.value,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RuleCondition:
        return cls(
            field=str(data["field"]),
            operation=str(data["operation"]),
            value=str(data["value"]),
        )


@dataclass
class RuleAction:
    action: str
    action_data: Optional[Union[Dict[str, Any], str, List[str]]] = None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"action": self.action}
        if self.action_data is not None:
            out["action_data"] = self.action_data
        return out

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RuleAction:
        return cls(action=str(data["action"]), action_data=data.get("action_data"))


@dataclass
class Rule:
    id: str
    domain_id: int
    name: str
    priority: int
    enabled: bool
    match_type: str
    conditions: List[RuleCondition]
    actions: List[RuleAction]
    failure_count: int
    created_at: str
    updated_at: str
    last_error: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Rule:
        return cls(
            id=str(data["id"]),
            domain_id=int(data["domain_id"]),
            name=str(data["name"]),
            priority=int(data["priority"]),
            enabled=bool(data["enabled"]),
            match_type=str(data["match_type"]),
            conditions=[
                RuleCondition.from_dict(c) for c in (data.get("conditions") or [])
            ],
            actions=[RuleAction.from_dict(a) for a in (data.get("actions") or [])],
            failure_count=int(data.get("failure_count", 0)),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            last_error=data.get("last_error"),
        )


@dataclass
class RuleDeliveryLogEntry:
    msg_id: str
    action: str
    status: str
    attempt: int
    timestamp: str
    http_status: Optional[int] = None
    error: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RuleDeliveryLogEntry:
        return cls(
            msg_id=str(data["msg_id"]),
            action=str(data["action"]),
            status=str(data["status"]),
            attempt=int(data["attempt"]),
            timestamp=str(data["timestamp"]),
            http_status=(
                int(data["http_status"])
                if data.get("http_status") is not None
                else None
            ),
            error=data.get("error"),
        )


# ── Inbound Webhooks ─────────────────────────────────────────────────────────


@dataclass
class InboundEndpoint:
    id: str
    domain_id: int
    name: str
    endpoint_id: str
    hmac_provider: HmacProvider  # "none" | "generic"
    enabled: bool
    has_secret: bool
    created_at: str
    updated_at: str

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> InboundEndpoint:
        provider: HmacProvider = "generic" if str(data["hmac_provider"]) == "generic" else "none"
        return cls(
            id=str(data["id"]),
            domain_id=int(data["domain_id"]),
            name=str(data["name"]),
            endpoint_id=str(data["endpoint_id"]),
            hmac_provider=provider,
            enabled=bool(data["enabled"]),
            has_secret=bool(data["has_secret"]),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
        )


@dataclass
class InboundEndpointSecret:
    endpoint: InboundEndpoint
    signing_secret: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> InboundEndpointSecret:
        return cls(
            endpoint=InboundEndpoint.from_dict(data["endpoint"]),
            signing_secret=data.get("signing_secret"),
        )


# ── Unified Outbound Webhooks ────────────────────────────────────────────────


@dataclass
class UnifiedWebhook:
    id: str
    scope: str
    kind: str
    name: str
    url: str
    events: List[str]
    subscribe_all: bool
    enabled: bool
    status: str
    failure_count: int
    rule_count: int
    created_at: str
    updated_at: str
    domain_id: Optional[int] = None
    domain_name: Optional[str] = None
    last_error: Optional[str] = None
    last_triggered_at: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> UnifiedWebhook:
        return cls(
            id=str(data["id"]),
            scope=str(data["scope"]),
            kind=str(data["kind"]),
            name=str(data["name"]),
            url=str(data["url"]),
            events=[str(e) for e in (data.get("events") or [])],
            subscribe_all=bool(data.get("subscribe_all", False)),
            enabled=bool(data.get("enabled", True)),
            status=str(data.get("status", "active")),
            failure_count=int(data.get("failure_count", 0)),
            rule_count=int(data.get("rule_count", 0)),
            created_at=str(data["created_at"]),
            updated_at=str(data["updated_at"]),
            domain_id=(
                int(data["domain_id"]) if data.get("domain_id") is not None else None
            ),
            domain_name=data.get("domain_name"),
            last_error=data.get("last_error"),
            last_triggered_at=data.get("last_triggered_at"),
        )


@dataclass
class UnifiedWebhookList:
    webhooks: List[UnifiedWebhook]
    mailboxes_limit: int
    mailboxes_used: int
    catchall_limit: int
    catchall_used: int
    mailboxes_allowed: bool

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> UnifiedWebhookList:
        return cls(
            webhooks=[
                UnifiedWebhook.from_dict(w) for w in (data.get("webhooks") or [])
            ],
            mailboxes_limit=int(data.get("mailboxes_limit", 1)),
            mailboxes_used=int(data.get("mailboxes_used", 0)),
            catchall_limit=int(data.get("catchall_limit", 5)),
            catchall_used=int(data.get("catchall_used", 0)),
            mailboxes_allowed=bool(data.get("mailboxes_allowed", False)),
        )


@dataclass
class WebhookSecretResult:
    webhook: UnifiedWebhook
    signing_secret: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> WebhookSecretResult:
        return cls(
            webhook=UnifiedWebhook.from_dict(data["webhook"]),
            signing_secret=data.get("signing_secret"),
        )


@dataclass
class WebhookDelivery:
    id: str
    event_type: str
    event_id: str
    status: str
    attempt: int
    created_at: str
    status_code: Optional[int] = None
    error: Optional[str] = None
    duration_ms: Optional[int] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> WebhookDelivery:
        return cls(
            id=str(data["id"]),
            event_type=str(data["event_type"]),
            event_id=str(data["event_id"]),
            status=str(data["status"]),
            attempt=int(data["attempt"]),
            created_at=str(data["created_at"]),
            status_code=(
                int(data["status_code"])
                if data.get("status_code") is not None
                else None
            ),
            error=data.get("error"),
            duration_ms=(
                int(data["duration_ms"])
                if data.get("duration_ms") is not None
                else None
            ),
        )


@dataclass
class TestWebhookResult:
    ok: bool
    duration_ms: int
    status_code: Optional[int] = None
    error: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TestWebhookResult:
        return cls(
            ok=bool(data["ok"]),
            duration_ms=int(data.get("duration_ms", 0)),
            status_code=(
                int(data["status_code"])
                if data.get("status_code") is not None
                else None
            ),
            error=data.get("error"),
        )


# ── Teams, Members & Unified API Tokens ──────────────────────────────────────


@dataclass
class TeamWorkspace:
    tenant_id: int
    plan_id: str
    role: str
    is_personal: bool

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TeamWorkspace:
        return cls(
            tenant_id=int(data["tenant_id"]),
            plan_id=str(data["plan_id"]),
            role=str(data["role"]),
            is_personal=bool(data["is_personal"]),
        )


@dataclass
class PendingInvitation:
    id: str
    tenant_id: int
    role: str
    invited_email: str
    created_at: str

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PendingInvitation:
        return cls(
            id=str(data["id"]),
            tenant_id=int(data["tenant_id"]),
            role=str(data["role"]),
            invited_email=str(data["invited_email"]),
            created_at=str(data["created_at"]),
        )


@dataclass
class TeamsOverview:
    active_teams: List[TeamWorkspace]
    pending_invitations: List[PendingInvitation]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TeamsOverview:
        return cls(
            active_teams=[
                TeamWorkspace.from_dict(t) for t in (data.get("active_teams") or [])
            ],
            pending_invitations=[
                PendingInvitation.from_dict(i)
                for i in (data.get("pending_invitations") or [])
            ],
        )


@dataclass
class TeamMember:
    id: str
    invited_email: str
    role: str
    status: str
    created_at: str
    user_id: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TeamMember:
        return cls(
            id=str(data["id"]),
            invited_email=str(data["invited_email"]),
            role=str(data["role"]),
            status=str(data["status"]),
            created_at=str(data["created_at"]),
            user_id=data.get("user_id"),
        )


@dataclass
class TokenInfo:
    id: str
    name: str
    access_mode: str
    scope: str
    created_at: str
    last_used_at: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TokenInfo:
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            access_mode=str(data.get("access_mode", "personal_full")),
            scope=str(data["scope"]),
            created_at=str(data["created_at"]),
            last_used_at=data.get("last_used_at"),
        )


@dataclass
class CreateTokenResult:
    token_info: TokenInfo
    token: str

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CreateTokenResult:
        return cls(
            token_info=TokenInfo.from_dict(data["token_info"]),
            token=str(data["token"]),
        )


# ── Billing, Stats & Load Testing ────────────────────────────────────────────


@dataclass
class BillingPlanLimits:
    max_custom_domains: int
    storage_limit_bytes: int
    max_msg_size_bytes: int
    daily_receive_limit: int
    smtp_rps_limit: int
    api_rps_limit: int
    max_seats: int
    daily_read_limit: Optional[int] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BillingPlanLimits:
        return cls(
            max_custom_domains=int(data["max_custom_domains"]),
            storage_limit_bytes=int(data["storage_limit_bytes"]),
            max_msg_size_bytes=int(data["max_msg_size_bytes"]),
            daily_read_limit=(
                int(data["daily_read_limit"])
                if data.get("daily_read_limit") is not None
                else None
            ),
            daily_receive_limit=int(data["daily_receive_limit"]),
            smtp_rps_limit=int(data["smtp_rps_limit"]),
            api_rps_limit=int(data["api_rps_limit"]),
            max_seats=int(data["max_seats"]),
        )


@dataclass
class BillingPlanUsage:
    storage_used_bytes: int
    daily_reads_used: int
    daily_received: int
    custom_domains_count: int
    active_seats: int

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BillingPlanUsage:
        return cls(
            storage_used_bytes=int(data["storage_used_bytes"]),
            daily_reads_used=int(data["daily_reads_used"]),
            daily_received=int(data["daily_received"]),
            custom_domains_count=int(data["custom_domains_count"]),
            active_seats=int(data["active_seats"]),
        )


@dataclass
class BillingPlan:
    workspace_plan: str
    catchall_provisioned: bool
    plus_cancel_at_period_end: bool
    limits: BillingPlanLimits
    account_tier: Optional[str] = None
    workspace_role: Optional[str] = None
    plus_status: Optional[str] = None
    plus_paid_until: Optional[str] = None
    usage: Optional[BillingPlanUsage] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BillingPlan:
        usage_raw = data.get("usage")
        return cls(
            account_tier=data.get("account_tier"),
            workspace_plan=str(data["workspace_plan"]),
            workspace_role=data.get("workspace_role"),
            catchall_provisioned=bool(data["catchall_provisioned"]),
            plus_status=data.get("plus_status"),
            plus_paid_until=data.get("plus_paid_until"),
            plus_cancel_at_period_end=bool(data["plus_cancel_at_period_end"]),
            limits=BillingPlanLimits.from_dict(data["limits"]),
            usage=(
                BillingPlanUsage.from_dict(usage_raw)
                if isinstance(usage_raw, Mapping)
                else None
            ),
        )


@dataclass
class DailyStatPoint:
    date: str
    received_count: int
    dropped_count: int
    injected_count: int
    inbound_webhook_count: int
    api_reads_count: int
    webhook_deliveries_ok: int
    webhook_deliveries_err: int
    bytes_received: int

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DailyStatPoint:
        return cls(
            date=str(data["date"]),
            received_count=int(data["received_count"]),
            dropped_count=int(data["dropped_count"]),
            injected_count=int(data["injected_count"]),
            inbound_webhook_count=int(data["inbound_webhook_count"]),
            api_reads_count=int(data["api_reads_count"]),
            webhook_deliveries_ok=int(data["webhook_deliveries_ok"]),
            webhook_deliveries_err=int(data["webhook_deliveries_err"]),
            bytes_received=int(data["bytes_received"]),
        )


@dataclass
class TeamStats:
    days: int
    stats: List[DailyStatPoint]

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TeamStats:
        return cls(
            days=int(data["days"]),
            stats=[DailyStatPoint.from_dict(s) for s in (data.get("stats") or [])],
        )


@dataclass
class LoadTestStatus:
    active: bool
    domain: str
    total_messages: int
    total_bytes: int
    rps: float
    latency_p50_ms: float
    latency_p95_ms: float
    latency_p99_ms: float
    session_id: Optional[str] = None
    recipient_prefix: Optional[str] = None
    header_token: Optional[str] = None
    started_at: Optional[str] = None
    expires_at: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> LoadTestStatus:
        return cls(
            active=bool(data["active"]),
            domain=str(data["domain"]),
            session_id=data.get("session_id"),
            recipient_prefix=data.get("recipient_prefix"),
            header_token=data.get("header_token"),
            total_messages=int(data.get("total_messages", 0)),
            total_bytes=int(data.get("total_bytes", 0)),
            rps=float(data.get("rps", 0.0)),
            latency_p50_ms=float(data.get("latency_p50_ms", 0.0)),
            latency_p95_ms=float(data.get("latency_p95_ms", 0.0)),
            latency_p99_ms=float(data.get("latency_p99_ms", 0.0)),
            started_at=data.get("started_at"),
            expires_at=data.get("expires_at"),
        )


@dataclass
class StartLoadTestResult:
    session_id: str
    target_prefix: str
    token_header: str
    active: bool
    domain: str
    recipient_prefix: str
    header_token: str
    max_duration_secs: Optional[int]
    total_messages: int
    total_bytes: int
    rps: float
    latency_p50_ms: float
    latency_p95_ms: float
    latency_p99_ms: float
    started_at: str
    expires_at: str
    max_rps: Optional[int] = None
    max_msgs: Optional[int] = None
    idle_timeout_secs: Optional[int] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> StartLoadTestResult:
        return cls(
            session_id=str(data["session_id"]),
            target_prefix=str(data["target_prefix"]),
            token_header=str(data["token_header"]),
            active=bool(data["active"]),
            domain=str(data["domain"]),
            recipient_prefix=str(data["recipient_prefix"]),
            header_token=str(data["header_token"]),
            max_duration_secs=int(data["max_duration_secs"]) if data.get("max_duration_secs") is not None else None,
            max_rps=int(data["max_rps"]) if data.get("max_rps") is not None else None,
            max_msgs=int(data["max_msgs"]) if data.get("max_msgs") is not None else None,
            idle_timeout_secs=(
                int(data["idle_timeout_secs"])
                if data.get("idle_timeout_secs") is not None
                else None
            ),
            total_messages=int(data.get("total_messages", 0)),
            total_bytes=int(data.get("total_bytes", 0)),
            rps=float(data.get("rps", 0.0)),
            latency_p50_ms=float(data.get("latency_p50_ms", 0.0)),
            latency_p95_ms=float(data.get("latency_p95_ms", 0.0)),
            latency_p99_ms=float(data.get("latency_p99_ms", 0.0)),
            started_at=str(data["started_at"]),
            expires_at=str(data["expires_at"]),
        )


@dataclass
class StopLoadTestResult:
    stopped: bool
    final_status: Optional[LoadTestStatus] = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> StopLoadTestResult:
        raw_status = data.get("final_status")
        return cls(
            stopped=bool(data["stopped"]),
            final_status=(
                LoadTestStatus.from_dict(raw_status)
                if isinstance(raw_status, Mapping)
                else None
            ),
        )
