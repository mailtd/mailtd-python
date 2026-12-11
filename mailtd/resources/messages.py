from __future__ import annotations

from typing import Optional, List, Tuple, TYPE_CHECKING

from mailtd.client import _from_dict
from mailtd.types import EmailSummary, EmailDetail, Attachment, MailAuthResults

if TYPE_CHECKING:
    from mailtd.client import _BaseClient


def _parse_auth_results(raw: object) -> Optional[MailAuthResults]:
    if isinstance(raw, dict):
        return _from_dict(MailAuthResults, raw)
    return None


def _parse_email_summary(raw: dict) -> EmailSummary:
    item = dict(raw)
    item["auth_results"] = _parse_auth_results(item.get("auth_results"))
    return _from_dict(EmailSummary, item)


class Messages:
    def __init__(self, client: _BaseClient):
        self._client = client

    def list(self, account_id: str, *, page: int = 1) -> Tuple[List[EmailSummary], int]:
        """List messages. Returns (messages, page). Up to 30 per page.

        Args:
            account_id: Account ID (UUID) or email address.
        """
        data = self._client._request("GET", f"/api/accounts/{account_id}/messages", params={"page": page})
        msgs = [_parse_email_summary(m) for m in (data.get("messages") or [])]
        return msgs, data.get("page", page)

    def get(self, account_id: str, message_id: str) -> EmailDetail:
        """Get a single message with full body and attachment metadata.

        Args:
            account_id: Account ID (UUID) or email address.
        """
        data = self._client._request("GET", f"/api/accounts/{account_id}/messages/{message_id}")
        item = dict(data)
        item["attachments"] = [_from_dict(Attachment, a) for a in (item.get("attachments") or [])]
        item["auth_results"] = _parse_auth_results(item.get("auth_results"))
        return _from_dict(EmailDetail, item)

    def delete(self, account_id: str, message_id: str) -> None:
        """Delete a single message.

        Args:
            account_id: Account ID (UUID) or email address.
        """
        self._client._request("DELETE", f"/api/accounts/{account_id}/messages/{message_id}")

    def get_source(self, account_id: str, message_id: str) -> bytes:
        """Download raw EML source of a message.

        Args:
            account_id: Account ID (UUID) or email address.
        """
        return self._client._request("GET", f"/api/accounts/{account_id}/messages/{message_id}/source", raw=True)

    def mark_as_read(self, account_id: str, message_id: str) -> None:
        """Mark a single message as read. Idempotent.

        Args:
            account_id: Account ID (UUID) or email address.
        """
        self._client._request("PUT", f"/api/accounts/{account_id}/messages/{message_id}/read")

    def batch_mark_as_read(
        self,
        account_id: str,
        *,
        ids: Optional[List[str]] = None,
        all: bool = False,
    ) -> int:
        """Batch mark messages as read. Returns count of updated messages.

        Args:
            account_id: Account ID (UUID) or email address.
        """
        body: dict = {}
        if ids:
            body["ids"] = ids
        if all:
            body["all"] = True
        data = self._client._request("PUT", f"/api/accounts/{account_id}/messages/read", json=body)
        return data["updated"]

    def get_attachment(self, account_id: str, message_id: str, index: int) -> bytes:
        """Download an attachment by its zero-based index.

        Args:
            account_id: Account ID (UUID) or email address.
        """
        return self._client._request("GET", f"/api/accounts/{account_id}/messages/{message_id}/attachments/{index}", raw=True)
