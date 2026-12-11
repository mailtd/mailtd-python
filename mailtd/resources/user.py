from __future__ import annotations

from typing import Optional, List, Tuple, TYPE_CHECKING

from mailtd.client import _from_dict
from mailtd.crypto import _build_reset_password_body
from mailtd.resources.messages import _parse_email_summary
from mailtd.types import ProUser, Account, AccountPage, EmailSummary, MailAuthSettings

if TYPE_CHECKING:
    from mailtd.client import _BaseClient


class User:
    def __init__(self, client: _BaseClient):
        self._client = client

    def get_me(self) -> ProUser:
        """Get the authenticated user's profile."""
        return _from_dict(ProUser, self._client._request("GET", "/api/user/me"))

    def get_mail_auth(self) -> MailAuthSettings:
        """Get Pro email authentication (SPF/DKIM/DMARC) verification & anti-spoofing settings."""
        return _from_dict(MailAuthSettings, self._client._request("GET", "/api/user/mail-auth"))

    def update_mail_auth(
        self, *, verify_enabled: bool, reject_spoofed: bool
    ) -> MailAuthSettings:
        """Update Pro email authentication (SPF/DKIM/DMARC) settings."""
        body = {
            "verify_enabled": bool(verify_enabled),
            "reject_spoofed": bool(reject_spoofed),
        }
        return _from_dict(
            MailAuthSettings,
            self._client._request("PUT", "/api/user/mail-auth", json=body),
        )

    def list_accounts_page(self, *, cursor: str = "") -> AccountPage:
        """List a page of mailboxes with cursor-based pagination."""
        params = {}
        if cursor:
            params["cursor"] = cursor
        data = self._client._request("GET", "/api/user/accounts", params=params or None)
        accounts = [_from_dict(Account, a) for a in (data.get("accounts") or [])]
        return AccountPage(accounts=accounts, next_cursor=data.get("next_cursor", ""))

    def list_accounts(self) -> List[Account]:
        """List all mailboxes under the Pro account.

        .. deprecated:: Use list_accounts_page() for cursor-based pagination.
        """
        return self.list_accounts_page().accounts

    def delete_account(self, account_id: str) -> None:
        """Delete a mailbox under the Pro account.

        Args:
            account_id: Account ID (UUID) or email address.
        """
        self._client._request("DELETE", f"/api/user/accounts/{account_id}")

    def reset_account_password(
        self,
        account_id: str,
        *,
        password: Optional[str] = None,
        auth_key: Optional[str] = None,
        address: Optional[str] = None,
    ) -> None:
        """Reset a mailbox password under the Pro account.

        If ``password`` is supplied the SDK derives the auth_key locally; for
        UUID account IDs ``address`` must be provided so the SDK can compute
        the Argon2 salt.

        Args:
            account_id: Account ID (UUID) or email address.
            password: New password (locally derived to auth_key).
            auth_key: New auth_key (sent as-is, takes precedence over password).
            address: Required when account_id is a UUID and password is used.
        """
        body = _build_reset_password_body(
            account_id, password=password, auth_key=auth_key, address=address
        )
        self._client._request("PUT", f"/api/user/accounts/{account_id}/reset-password", json=body)

    def list_account_messages(
        self, account_id: str, *, page: int = 1
    ) -> Tuple[List[EmailSummary], int]:
        """List messages for a specific mailbox under the Pro account.

        Args:
            account_id: Account ID (UUID) or email address.
        """
        data = self._client._request("GET", f"/api/user/accounts/{account_id}/messages", params={"page": page})
        msgs = [_parse_email_summary(m) for m in (data.get("messages") or [])]
        return msgs, data.get("page", page)
