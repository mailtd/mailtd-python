<p align="center">
  <a href="https://mail.td">
    <img src="https://mail.td/logo-readme.svg" width="180" alt="Mail.td">
  </a>
</p>

<p align="center">
  <a href="https://pypi.org/project/mailtd/"><img src="https://img.shields.io/pypi/v/mailtd" alt="PyPI Version"></a>
  <a href="https://pypi.org/project/mailtd/"><img src="https://img.shields.io/pypi/dm/mailtd" alt="PyPI Downloads"></a>
  <img src="https://img.shields.io/badge/Python-3.9%2B-3776AB" alt="Python 3.9+">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-4C9A2A" alt="MIT License"></a>
</p>

# Mail.td Python SDK

Official Python (`>=3.9`) SDK for **[Mail.td](https://mail.td)** — a receive-only email platform for **Personal Mailboxes** and **Email Testing (Private Inboxes)**.

### What you can do

- **Personal Mailboxes** — create receive-only mailboxes on system or verified custom domains, list and read incoming emails (plain text, HTML, attachments), and manage webhooks and API tokens.
- **Email Testing / Private Inboxes** — receive mail on unlimited `*@domain` addresses for QA, staging, and automated tests, wait for incoming emails with server-side `?wait=` long-polling, inject synthetic test emails over HTTP, and configure rules.
- **Pure Python stdlib** — zero third-party runtime dependencies, typed dataclasses (`PEP 561`), context manager support (`with MailTD(...) as client:`), and automatic retries for read-only requests on HTTP 429 and 503. Writes and reads with `?delete` are never replayed by the retry loop.

## Installation

The v3 SDK uses the Mail.td HTTP API v2. With Python 3.9 or newer, create a virtual environment and install the published package.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install mailtd
```

This guide describes the source in this checkout. To try it before release, install the SDK directory containing `pyproject.toml` instead. From that directory, run `python -m pip install .` in your virtual environment.

## Quick Start

### Create a random mailbox

The generated password is six characters long and includes uppercase letters, lowercase letters and digits.

Each call generates an address on a system domain and a new password. With no API token, the SDK computes proof of work locally. A personal API token skips this step. The SDK keeps the original client credentials unchanged and never switches to guest mode on an authentication error.

Save this as `quick.py` and run `python quick.py`. To create a mailbox under your personal account instead, replace `MailTD()` with `MailTD(token)` using your personal API token.

```python
from mailtd import MailTD

with MailTD() as client:
    box = client.quick()
    print("Send a message to", box.address, flush=True)

with MailTD(box.token) as inbox:
    message = inbox.wait_for_account_email(box.id)
    print(message["subject"] if message else "No message arrived within 30 seconds")
```

Save `box.password` and `box.token` securely. The returned `QuickMailbox` hides both in its default representation. This SDK is synchronous. In an asyncio application, run `await asyncio.to_thread(client.quick)` to keep the event loop responsive.

Only an explicit server challenge can trigger another creation attempt. The SDK waits at least one second between attempts, reuses the same address and password, and handles up to three difficulty increases. It does not repeat a failed POST on a network error or HTTP 429.

### Personal Mailboxes

1. Sign in to [API Tokens](https://mail.td/pro/tokens) and select your personal workspace. Create a personal API token (`personal_full`) and copy its `td_` value.
2. Set `MAILTD_TOKEN` to that token and `MAILTD_MAILBOX_PASSWORD` to a new, strong password for the mailbox. Keep both private. In Bash, paste each value at the hidden prompt.

```bash
read -r -s -p "Mail.td API token: " MAILTD_TOKEN
echo
read -r -s -p "New mailbox password: " MAILTD_MAILBOX_PASSWORD
echo
export MAILTD_TOKEN MAILTD_MAILBOX_PASSWORD
```

3. Save the example as `first_mail.py` and run `python first_mail.py`. Each run creates a new mailbox.
4. Send an email from your usual email app to the printed address within 60 seconds. The program prints the first message’s subject and plain text. Mail.td only receives mail. Use a test message without sensitive information.

`list_system_domains()` returns system domain names only. `list_available_domains()` also includes your verified custom domains when Pro is active. Each `MailboxDomain` has a `domain` attribute.

```python
import os
from secrets import token_hex
from mailtd import MailTD

with MailTD(os.environ["MAILTD_TOKEN"]) as client:
    domains = client.list_available_domains()
    if not domains:
        raise RuntimeError("No mailbox domains available")
    account = client.create_account(
        f"inbox-{token_hex(6)}@{domains[0].domain}",
        password=os.environ["MAILTD_MAILBOX_PASSWORD"],
    )

    print("Send email to", account["address"], flush=True)
    print("Mailbox ID", account["id"])
    first = client.wait_for_account_email(account["id"], timeout=60)
    if first:
        message = client.get_account_message(account["id"], first["id"])
        print(message["subject"], message["text_body"])
    else:
        print("No message arrived within 60 seconds")
```

If the wait expires, the mailbox still exists. Keep its ID and call `client.list_account_messages(account["id"], page=1)` with that ID to check again. Rerunning the entire example creates another address.

### Email Testing / Private Inboxes

Signup creates your hosted domain automatically. Call `client.catchall.list_domains()` with a personal token and select the domain marked `is_hosted_subdomain`. A scoped token lists domains in its bound workspace. Send a message to `alice@` followed by your actual domain. You can use this address immediately without creating a mailbox.

```python
import os
from mailtd import MailTD

with MailTD(os.environ["MAILTD_TOKEN"]) as client:
    # "private" queries all active private domains (or pass an exact domain).
    # "alice" is any recipient prefix before @ (e.g. alice@t-abc12345.qmq.me; use "*" for all inboxes).
    page = client.catchall.wait_for_email("private", "alice", wait="30s")
    if page.msgs:
        latest = page.msgs[0]
        message = client.catchall.get_message(latest.domain, latest.id)
        print(message.subject, message.text_plain)
    else:
        print("No message arrived within 30 seconds")
```

Any `*@<your-domain>` address works without pre-creating mailboxes. `wait` accepts duration strings (`"30s"`, `"1m"`) or numeric seconds (`wait=30`, `wait=2.5`); call `client.catchall.list_messages("private", "alice")` to fetch immediately without waiting.

## Help and troubleshooting

Run `python -m pydoc mailtd.MailTD` to see the available client methods.

- **Missing method** — Check which SDK version your project uses. The installation section explains how to run this checkout.
- **401 or 403** — Verify the token and workspace. A scoped testing token cannot create a personal mailbox.
- **No private mail** — Confirm that the recipient uses your active domain and the same local part as the example (`alice`). Check whether a DROP rule matched.

## Error Handling

All non-2xx API responses raise `APIError` with structured status, error code, message, `request_id`, and `details`:

```python
import os
from mailtd import APIError, MailTD

with MailTD(os.environ["MAILTD_TOKEN"]) as client:
    try:
        client.catchall.list_domains()
    except APIError as err:
        print(err.status, err.code, err.message, err.request_id)
```

## Personal mailbox operations

`client.list_user_accounts(cursor=..., q=...)` returns owned accounts and a next cursor. `client.wait_for_account_email(account_id, subject="login", sender="example.org")` polls page one for a case-insensitive match, including existing mail. Defaults are a 30-second polling window and 1.5-second interval. Expiry returns `None`. HTTP timeouts and retries apply separately.

Use `get_account_message_source(account_id, message_id)` and `download_account_attachment(account_id, message_id, index)` for bytes. `mark_account_message_read(account_id, message_id)` marks one message read. `clear_account_messages(account_id)` deletes all messages in that mailbox.

## Private SSE

```python
from contextlib import closing
from threading import Event

stop = Event()
with closing(client.catchall.stream_messages("private", "alice", backfill=True, cancel=stop)) as stream:
    for message in stream:
        print(message["id"], message["subject"])
        break
```

Use `closing` for early exit. Another thread can call `stop.set()` to interrupt backoff or stop at the next line, heartbeat or socket timeout. Keep the read timeout above the server heartbeat interval (25 seconds).

SSE uses the client's Bearer header. Use a token bound to the target workspace. API tokens ignore `X-Tenant-Id`. Omit the inbox to subscribe across the domain. Summaries include the message ID, domain ID, local part, sender, subject, raw size and optional tags. Fetch details by ID when needed.

The subscription uses the client's retry budget (default 3 reconnects in total) for disconnects, server drain, HTTP 429 and 503. Authentication failures and stream errors such as `quota_exceeded` or `slow_consumer` terminate the subscription. In-stream API errors retain HTTP status 200. Check the error code. Exhaustion raises or returns an error.

Optional backfill opens the new stream first, then reads the newest 50 inbox rows, oldest first within that page. This consumes read quota and can include earlier mail. The last 512 message IDs are deduplicated. Larger gaps require reconciliation through the paginated inbox API. Backfill is off by default.

## Scoped credentials and injection

Administrators can create `catchall_scoped` tokens in personal and team workspaces. Choose `read`, `write` or `admin`. Omitting scope retains the server default of `admin`. Never send scope with `personal_full`. Keep the returned one-time token secret.

```python
issued = client.tokens.create("CI reader", access_mode="catchall_scoped", scope="read")
result = client.catchall.inject_email(domain, "alice", raw)
if not result.dropped:
    print(result.id)
```

DROP keeps `status="dropped"`, `domain` and `to` with `dropped=True` and `id=None`. Stored responses keep the original ID.

## API gateways

`base_url` accepts an origin, a proxy prefix, or a URL ending in `/api` or `/api/v2`. Set `exact_base_url=True` if your gateway already routes a custom path directly to API v2.

## Documentation

Full API reference, webhook signing guide, and MCP integration docs: [https://mail.td/api](https://mail.td/api).

## License

MIT — see [LICENSE](LICENSE).
