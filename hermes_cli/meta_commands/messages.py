from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sqlite3
import sys
from datetime import datetime, timezone

from hermes_cli.colors import color, Colors

from ._helpers import (
    DEFAULT_TENANT,
    c,
    fail,
    get_default_page_id,
    get_meta_oauth,
    info,
    load_config,
    resolve_page_token,
    run_async,
    success,
    warn,
)

logger = logging.getLogger(__name__)


def register(subparsers):
    msg = subparsers.add_parser(
        "messages",
        help="Send, listen, and inspect Meta messages",
    )
    msg_sub = msg.add_subparsers(
        dest="messages_command",
        help="Message subcommands",
    )

    listen = msg_sub.add_parser("listen", help="Stream incoming messages to stdout")
    listen.add_argument("--page", default=None, help="Page ID to filter")
    listen.add_argument("--ig", default=None, help="Instagram account ID to filter")
    listen.add_argument(
        "--tail",
        type=int,
        default=None,
        help="Show last N messages and continue listening",
    )
    listen.set_defaults(func=_handle_listen)

    send_cmd = msg_sub.add_parser("send", help="Send a test message")
    send_cmd.add_argument("--to", required=True, help="Recipient PSID/IGSID")
    send_cmd.add_argument("--text", required=True, help="Message text")
    send_cmd.add_argument("--page", default=None, help="Page ID")
    send_cmd.add_argument(
        "--channel",
        choices=["messenger", "instagram"],
        default="messenger",
    )
    send_cmd.set_defaults(func=_handle_send)

    history = msg_sub.add_parser("history", help="Show conversation history")
    history.add_argument(
        "--with",
        dest="with_user",
        required=True,
        help="PSID or IGSID of the contact",
    )
    history.add_argument("--page", default=None, help="Page ID")
    history.add_argument("--limit", type=int, default=20, help="Maximum messages")
    history.set_defaults(func=_handle_history)

    window = msg_sub.add_parser("window", help="Check 24-hour messaging window")
    window.add_argument(
        "--with",
        dest="with_user",
        required=True,
        help="PSID or IGSID of the contact",
    )
    window.add_argument("--page", default=None, help="Page ID")
    window.set_defaults(func=_handle_window)


def _resolve_page(page_arg: str | None) -> str:
    page_id = (page_arg or get_default_page_id()).strip()
    if not page_id:
        fail("No Page ID specified. Use --page or connect a Page first.")
    return page_id


def _handle_send(args: argparse.Namespace) -> None:
    page_id = _resolve_page(args.page)
    token = resolve_page_token(page_id)
    if not token:
        fail(f"No page access token for {page_id}.")

    from plugins.platforms.meta.send import MetaChannel, MetaSendClient

    channel = MetaChannel(args.channel)
    client = MetaSendClient(
        api_version=get_meta_oauth()._api_version,
        page_access_token=token,
    )

    async def do_send():
        return await client.send_text(
            page_id=page_id,
            recipient_id=args.to,
            text=args.text,
            channel=channel,
        )

    try:
        result = run_async(do_send())
    except Exception as exc:
        fail(str(exc))

    if result.get("success"):
        success(f"Message sent to {args.to}.")
        if result.get("message_id"):
            print(f"Message ID: {result['message_id']}")
    else:
        fail(f"Send failed: {result.get('error')}")


def _handle_history(args: argparse.Namespace) -> None:
    from hermes_constants import get_hermes_home

    page_id = _resolve_page(args.page)
    sender_id = args.with_user.strip()
    tenant_id = DEFAULT_TENANT

    db_path = get_hermes_home() / "state.db"
    if not db_path.exists():
        fail(f"Hermes state database not found at {db_path}.")

    try:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        # Match any channel for this tenant/page/sender
        pattern = f"meta:{tenant_id}:{page_id}:%:{sender_id}"
        rows = conn.execute(
            "SELECT m.timestamp, m.role, m.content FROM messages m "
            "JOIN sessions s ON s.id = m.session_id "
            "WHERE s.source LIKE ? AND m.active = 1 "
            "ORDER BY m.timestamp DESC LIMIT ?",
            (pattern, args.limit),
        ).fetchall()
        conn.close()
    except Exception as exc:
        fail(f"Could not read state database: {exc}")

    if not rows:
        print("No conversation history found.")
        return

    print(color(f"Recent history with {sender_id}", Colors.BOLD))
    for row in reversed(rows):
        ts = datetime.fromtimestamp(row["timestamp"], tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S UTC"
        )
        content = row["content"] or ""
        print(f"[{ts}] {row['role']}: {content[:500]}{'...' if len(content) > 500 else ''}")


def _handle_window(args: argparse.Namespace) -> None:
    from plugins.platforms.meta.dedup import MetaDedupStore
    from plugins.platforms.meta.types import MetaAddress, MetaChannel
    from hermes_constants import get_hermes_dir

    page_id = _resolve_page(args.page)
    sender_id = args.with_user.strip()
    tenant_id = DEFAULT_TENANT

    db_path = str(get_hermes_dir("meta", "meta"))
    store = MetaDedupStore(db_path)

    try:
        for channel in (MetaChannel.MESSENGER, MetaChannel.INSTAGRAM):
            addr = MetaAddress(
                tenant_id=tenant_id,
                page_id=page_id,
                channel=channel,
                sender_id=sender_id,
            )
            if store.is_within_24h_window(addr.chat_id):
                print(
                    f"24-hour window is OPEN for {channel.value} "
                    f"conversation {addr.chat_id}"
                )
                return
        print(
            f"24-hour window is CLOSED for {sender_id}. "
            "Wait for an inbound message or use a message tag."
        )
    finally:
        store.close()


def _handle_listen(args: argparse.Namespace) -> None:
    from hermes_constants import get_hermes_dir
    from plugins.platforms.meta.dedup import MetaDedupStore
    from plugins.platforms.meta.token_store import MetaTokenStore
    from plugins.platforms.meta.types import MetaChannel, MetaPageConfig, MetaTenantConfig
    from plugins.platforms.meta.webhooks import MetaWebhookHandler

    try:
        from aiohttp import web
    except ImportError as exc:
        fail(f"aiohttp is required for the webhook listener: {exc}")

    from ._helpers import get_app_credentials

    app_id, app_secret, verify_token = get_app_credentials()
    if not app_id or not app_secret or not verify_token:
        fail("META_APP_ID, META_APP_SECRET, and META_VERIFY_TOKEN are required.")

    cfg = load_config()
    meta = cfg.get("meta") or {}
    tenant_id = DEFAULT_TENANT

    tenant = MetaTenantConfig(tenant_id=tenant_id)
    for pid, pcfg in (meta.get("pages") or {}).items():
        if not isinstance(pcfg, dict):
            continue
        token = resolve_page_token(pid)
        if not token:
            continue
        ig_id = pcfg.get("instagram_business_account_id", "")
        channels = [MetaChannel.MESSENGER]
        if ig_id:
            channels.append(MetaChannel.INSTAGRAM)
        tenant.pages[pid] = MetaPageConfig(
            page_id=pid,
            name=pcfg.get("name", ""),
            page_access_token=token,
            instagram_business_account_id=ig_id,
            enabled_channels=channels,
        )

    token_store = MetaTokenStore(
        app_secret=app_secret,
        verify_token=verify_token,
        tenant_configs={tenant_id: tenant},
    )
    token_store.hydrate_from_auth()

    db_path = str(get_hermes_dir("meta", "meta"))
    dedup = MetaDedupStore(db_path)

    handler = MetaWebhookHandler(
        verify_token=verify_token,
        app_secret=app_secret,
        token_store=token_store,
        dedup_store=dedup,
        tenant_id=tenant_id,
    )

    async def on_message(event):
        ts = ""
        if event.timestamp:
            ts = event.timestamp.strftime("%Y-%m-%d %H:%M:%S UTC")
        text = event.text or ""
        print(
            f"[{ts}] {event.source.chat_id} [{event.message_type.value}] {text[:500]}"
            f"{'...' if len(text) > 500 else ''}"
        )

    handler.set_message_callback(on_message)

    app = web.Application()
    path = meta.get("webhook_path", "/meta/webhook")
    if not path.startswith("/"):
        path = "/" + path
    app.router.add_get(path, handler.handle_get)
    app.router.add_post(path, handler.handle_post)
    app.router.add_get("/meta/health", _health_handler)

    host = str(meta.get("webhook_host", "0.0.0.0"))
    port = int(meta.get("webhook_port", "8091"))

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    runner = web.AppRunner(app)
    loop.run_until_complete(runner.setup())
    site = web.TCPSite(runner, host, port)
    loop.run_until_complete(site.start())

    info(f"Listening for Meta webhooks on {host}:{port}{path}")
    print("Press Ctrl+C to stop.", file=sys.stderr)

    def shutdown():
        info("Stopping listener...")
        loop.call_soon_threadsafe(loop.stop)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, shutdown)
        except (NotImplementedError, ValueError):
            pass

    try:
        loop.run_forever()
    finally:
        loop.run_until_complete(runner.cleanup())
        dedup.close()
        loop.close()


async def _health_handler(request):
    from aiohttp import web

    return web.json_response({"status": "ok", "platform": "meta"})
