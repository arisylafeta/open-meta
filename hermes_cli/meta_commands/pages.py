from __future__ import annotations

import argparse
import json
import logging

import httpx
from hermes_cli.colors import color, Colors

from ._helpers import (
    DEFAULT_TENANT,
    c,
    fail,
    get_meta_oauth,
    load_meta_auth,
    remove_page_config,
    resolve_page_token,
    run_async,
    set_page_config,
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
    pages = subparsers.add_parser(
        "pages",
        help="Manage connected Facebook Pages",
    )
    pages_sub = pages.add_subparsers(
        dest="pages_command",
        help="Page subcommands",
    )

    list_cmd = pages_sub.add_parser("list", help="List connected Pages")
    list_cmd.add_argument("--json", action="store_true", help="Output as JSON")
    list_cmd.set_defaults(func=_handle_list)

    connect = pages_sub.add_parser("connect", help="Subscribe a Page to webhooks")
    connect.add_argument("page_id", help="Facebook Page ID")
    connect.add_argument("--name", default=None, help="Alias/name for the page")
    connect.set_defaults(func=_handle_connect)

    disconnect = pages_sub.add_parser("disconnect", help="Disconnect a Page")
    disconnect.add_argument("page_id", help="Facebook Page ID")
    disconnect.add_argument(
        "--yes",
        action="store_true",
        help="Skip confirmation prompt",
    )
    disconnect.set_defaults(func=_handle_disconnect)


def _fetch_pages() -> list[dict]:
    oauth = get_meta_oauth()
    meta = load_meta_auth()
    token = meta.get("long_lived_user_token", "")
    if not token:
        fail("No Meta user token. Run 'meta auth login'.")
    return run_async(oauth.get_pages(token))


def _handle_list(args: argparse.Namespace) -> None:
    pages = _fetch_pages()
    items = [
        {
            "id": page.get("id"),
            "name": page.get("name", ""),
            "instagram_business_account_id": (
                page.get("instagram_business_account") or {}
            ).get("id", ""),
        }
        for page in pages
    ]

    if args.json:
        print(json.dumps(items, indent=2))
        return

    print(color("Connected Meta Pages", Colors.BOLD))
    if not items:
        print("No pages found. Run 'meta auth login' first.")
        return
    for page in items:
        ig = page.get("instagram_business_account_id", "")
        line = f"  • {page.get('name', '')} ({page['id']})"
        if ig:
            line += f" [IG: {ig}]"
        print(line)


def _handle_connect(args: argparse.Namespace) -> None:
    page_id = args.page_id.strip()
    pages = _fetch_pages()

    page_info = None
    for page in pages:
        if str(page.get("id", "")) == page_id:
            page_info = page
            break

    if not page_info:
        fail(
            f"Page {page_id} not found in your Meta accounts. "
            "Run 'meta assets list'."
        )

    page_token = page_info.get("access_token", "")
    if not page_token:
        fail(
            f"No access token returned for page {page_id}. "
            "You may lack admin permissions on this Page."
        )

    name = page_info.get("name", "")
    ig = page_info.get("instagram_business_account")
    ig_id = str(ig.get("id", "")) if isinstance(ig, dict) else ""

    oauth = get_meta_oauth()
    try:
        result = run_async(
            oauth.subscribe_page_to_webhooks(page_id, page_token, DEFAULT_WEBHOOK_FIELDS)
        )
    except Exception as exc:
        fail(f"Failed to subscribe page to webhooks: {exc}")

    set_page_config(
        page_id=page_id,
        page_token=page_token,
        name=name,
        instagram_business_account_id=ig_id,
        alias=args.name,
    )

    success(f"Connected page {name or page_id} ({page_id}).")
    print(f"Webhook subscription: {result.get('success', True)}")
    if ig_id:
        print(f"Linked Instagram account: {ig_id}")


def _handle_disconnect(args: argparse.Namespace) -> None:
    page_id = args.page_id.strip()
    token = resolve_page_token(page_id)

    if token:
        oauth = get_meta_oauth()
        try:
            run_async(_unsubscribe_page(oauth, page_id, token))
        except Exception as exc:
            warn(f"Could not unsubscribe page from webhooks: {exc}")
    else:
        warn("No page access token found; skipping webhook unsubscription.")

    if not args.yes:
        try:
            resp = input(f"Disconnect page {page_id}? [y/N]: ")
        except (EOFError, KeyboardInterrupt):
            print()
            resp = "n"
        if resp.lower() not in ("y", "yes"):
            print("Cancelled.")
            return

    remove_page_config(page_id)
    success(f"Disconnected page {page_id}.")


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
