from __future__ import annotations

import argparse
import json
import logging

import httpx
from hermes_cli.colors import color, Colors

from ._helpers import (
    c,
    fail,
    get_meta_oauth,
    load_config,
    resolve_page_token,
    run_async,
    success,
    warn,
)

logger = logging.getLogger(__name__)

DEFAULT_WEBHOOK_FIELDS = [
    "messages",
    "messaging_postbacks",
    "message_deliveries",
    "message_reads",
]


def register(subparsers):
    wh = subparsers.add_parser(
        "webhooks",
        help="Manage Meta webhook subscriptions",
    )
    wh_sub = wh.add_subparsers(
        dest="webhooks_command",
        help="Webhook subcommands",
    )

    verify = wh_sub.add_parser("verify", help="Test webhook verification locally")
    verify.add_argument(
        "--url",
        default=None,
        help="Webhook URL to test (default: local webhook endpoint)",
    )
    verify.add_argument(
        "--token",
        default=None,
        help="Verify token (default: META_VERIFY_TOKEN)",
    )
    verify.set_defaults(func=_handle_verify)

    register_cmd = wh_sub.add_parser(
        "register",
        help="Subscribe a Page to webhook fields",
    )
    register_cmd.add_argument("page_id", help="Facebook Page ID")
    register_cmd.add_argument(
        "--fields",
        default=None,
        help="Comma-separated webhook fields (default: messaging set)",
    )
    register_cmd.set_defaults(func=_handle_register)

    unregister = wh_sub.add_parser(
        "unregister",
        help="Unsubscribe a Page from webhooks",
    )
    unregister.add_argument("page_id", help="Facebook Page ID")
    unregister.set_defaults(func=_handle_unregister)

    status = wh_sub.add_parser(
        "status",
        help="Show webhook subscriptions for a Page",
    )
    status.add_argument("page_id", help="Facebook Page ID")
    status.set_defaults(func=_handle_status)

    test = wh_sub.add_parser("test", help="Send a test webhook event")
    test.add_argument("page_id", help="Facebook Page ID")
    test.add_argument(
        "--type",
        choices=["text", "image", "reaction"],
        default="text",
        help="Type of test event",
    )
    test.add_argument(
        "--to",
        default=None,
        help="Recipient PSID/IGSID",
    )
    test.set_defaults(func=_handle_test)


def _resolve_verify_token(token: str | None) -> str:
    if token:
        return token
    from hermes_cli.config import get_env_value

    tok = get_env_value("META_VERIFY_TOKEN") or ""
    if tok:
        return tok
    cfg = load_config()
    return str((cfg.get("meta") or {}).get("verify_token", ""))


def _resolve_webhook_url(url: str | None) -> str:
    if url:
        return url
    cfg = load_config()
    meta = cfg.get("meta") or {}
    host = meta.get("webhook_host", "0.0.0.0")
    port = meta.get("webhook_port", "8091")
    path = meta.get("webhook_path", "/meta/webhook")
    if host == "0.0.0.0":
        host = "localhost"
    return f"http://{host}:{port}{path}"


def _handle_verify(args: argparse.Namespace) -> None:
    url = _resolve_webhook_url(args.url)
    token = _resolve_verify_token(args.token)
    if not token:
        fail("No verify token configured. Set META_VERIFY_TOKEN.")

    challenge = "1234567890"
    params = {
        "hub.mode": "subscribe",
        "hub.verify_token": token,
        "hub.challenge": challenge,
    }

    try:
        response = httpx.get(url, params=params, timeout=30.0)
    except Exception as exc:
        fail(f"Could not reach webhook URL {url}: {exc}")

    if response.status_code == 200 and response.text == challenge:
        success(f"Webhook verification succeeded: {url}")
    else:
        fail(
            f"Webhook verification failed. Status {response.status_code}, "
            f"body: {response.text[:200]}"
        )


def _handle_register(args: argparse.Namespace) -> None:
    page_id = args.page_id.strip()
    token = resolve_page_token(page_id)
    if not token:
        fail(
            f"No page access token found for {page_id}. "
            f"Run 'meta pages connect {page_id}'."
        )

    if args.fields:
        fields = [f.strip() for f in args.fields.split(",") if f.strip()]
    else:
        fields = DEFAULT_WEBHOOK_FIELDS

    oauth = get_meta_oauth()
    try:
        result = run_async(oauth.subscribe_page_to_webhooks(page_id, token, fields))
    except Exception as exc:
        fail(str(exc))

    success(f"Registered webhooks for page {page_id}.")
    print(json.dumps(result, indent=2, default=str))


def _handle_unregister(args: argparse.Namespace) -> None:
    page_id = args.page_id.strip()
    token = resolve_page_token(page_id)
    if not token:
        fail(f"No page access token found for {page_id}.")

    oauth = get_meta_oauth()
    try:
        run_async(_unsubscribe_page(oauth, page_id, token))
    except Exception as exc:
        fail(str(exc))

    success(f"Unregistered webhooks for page {page_id}.")


async def _unsubscribe_page(oauth, page_id: str, page_token: str) -> dict:
    api_version = oauth._api_version
    url = f"https://graph.facebook.com/{api_version}/{page_id}/subscribed_apps"
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.delete(url, params={"access_token": page_token})
        data = response.json()
        if response.status_code >= 400 or data.get("error"):
            msg = data.get("error", {}).get("message", "unsubscribe failed")
            raise RuntimeError(msg)
        return data


def _handle_status(args: argparse.Namespace) -> None:
    page_id = args.page_id.strip()
    token = resolve_page_token(page_id)
    if not token:
        fail(
            f"No page access token found for {page_id}. "
            f"Run 'meta pages connect {page_id}'."
        )

    oauth = get_meta_oauth()
    try:
        result = run_async(oauth.get_page_subscriptions(page_id, token))
    except Exception as exc:
        fail(str(exc))

    print(color(f"Webhook subscriptions for {page_id}", Colors.BOLD))
    print(json.dumps(result, indent=2, default=str))


def _handle_test(args: argparse.Namespace) -> None:
    page_id = args.page_id.strip()
    token = resolve_page_token(page_id)
    if not token:
        fail(
            f"No page access token found for {page_id}. "
            f"Run 'meta pages connect {page_id}'."
        )

    if not args.to:
        print(
            "Use 'meta messages send --to PSID --text ...' to send a real test message."
        )
        return

    if args.type != "text":
        warn(
            f"Test type '{args.type}' is not yet implemented by this CLI; "
            "sending a plain text test message instead."
        )

    from plugins.platforms.meta.send import MetaChannel, MetaSendClient

    api_version = get_meta_oauth()._api_version
    client = MetaSendClient(api_version=api_version, page_access_token=token)
    text = f"Test message from meta ({args.type})"

    async def send():
        return await client.send_text(
            page_id=page_id,
            recipient_id=args.to,
            text=text,
            channel=MetaChannel.MESSENGER,
        )

    try:
        result = run_async(send())
    except Exception as exc:
        fail(str(exc))

    if result.get("success"):
        success(f"Test message sent to {args.to}.")
        print(f"Message ID: {result.get('message_id')}")
    else:
        fail(f"Test message failed: {result.get('error')}")
