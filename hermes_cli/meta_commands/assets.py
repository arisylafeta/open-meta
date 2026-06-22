from __future__ import annotations

import argparse
import json
import logging

import httpx
from hermes_cli.colors import color, Colors

from ._helpers import (
    DEFAULT_TENANT,
    _redact_page_dict,
    c,
    fail,
    get_meta_oauth,
    load_meta_auth,
    resolve_page_token,
    run_async,
    warn,
)

logger = logging.getLogger(__name__)


def register(subparsers):
    assets = subparsers.add_parser(
        "assets",
        help="List and inspect Meta Pages and Instagram accounts",
    )
    assets_sub = assets.add_subparsers(
        dest="assets_command",
        help="Asset subcommands",
    )

    list_cmd = assets_sub.add_parser("list", help="List connected assets")
    list_cmd.add_argument(
        "--type",
        choices=["page", "instagram", "business"],
        default=None,
        help="Filter by asset type",
    )
    list_cmd.add_argument("--json", action="store_true", help="Output as JSON")
    list_cmd.set_defaults(func=_handle_list)

    inspect = assets_sub.add_parser("inspect", help="Inspect a specific asset")
    inspect.add_argument("asset_id", help="Page ID or Instagram account ID")
    inspect.set_defaults(func=_handle_inspect)


async def _fetch_pages() -> list[dict]:
    oauth = get_meta_oauth()
    meta = load_meta_auth()
    token = meta.get("long_lived_user_token", "")
    if not token:
        fail("No Meta user token. Run 'meta auth login'.")
    return await oauth.get_pages(token)


def _handle_list(args: argparse.Namespace) -> None:
    pages = run_async(_fetch_pages())

    if args.type == "instagram":
        items = [
            page
            for page in pages
            if isinstance(page.get("instagram_business_account"), dict)
        ]
    elif args.type == "business":
        items = [
            page
            for page in pages
            if isinstance(page.get("instagram_business_account"), dict)
        ]
    elif args.type == "page":
        items = pages
    else:
        items = pages

    # Redact access tokens before printing
    redacted_items = [_redact_page_dict(page) for page in items]

    if args.json:
        print(json.dumps(redacted_items, indent=2, default=str))
        return

    print(color("Meta assets", Colors.BOLD))
    if not redacted_items:
        print("No assets found.")
        return

    for page in redacted_items:
        ig = page.get("instagram_business_account")
        has_ig = "yes" if isinstance(ig, dict) and ig.get("id") else "no"
        ig_id = ig.get("id", "") if isinstance(ig, dict) else ""
        print(f"  {page.get('name', '')} ({page.get('id', '')})")
        print(f"    Type: page | Instagram linked: {has_ig}")
        if ig_id:
            print(f"    Instagram ID: {ig_id}")


def _handle_inspect(args: argparse.Namespace) -> None:
    asset_id = args.asset_id.strip()
    pages = run_async(_fetch_pages())

    for page in pages:
        if str(page.get("id", "")) == asset_id:
            print(color(f"Asset: {page.get('name', '')}", Colors.BOLD))
            print(json.dumps(page, indent=2, default=str))
            return

    for page in pages:
        ig = page.get("instagram_business_account")
        if isinstance(ig, dict) and str(ig.get("id", "")) == asset_id:
            print(
                color(
                    f"Instagram account linked to page {page.get('name', '')} "
                    f"({page.get('id', '')})",
                    Colors.BOLD,
                )
            )
            print(json.dumps(ig, indent=2, default=str))
            return

    # Fallback: query the Graph API directly with the best available token.
    token = resolve_page_token() or load_meta_auth().get("long_lived_user_token", "")
    if not token:
        fail("No token available to inspect asset.")

    oauth = get_meta_oauth()
    api_version = oauth._api_version

    async def fetch():
        async with httpx.AsyncClient(timeout=30.0) as client:
            url = f"https://graph.facebook.com/{api_version}/{asset_id}"
            response = await client.get(
                url,
                params={
                    "access_token": token,
                    "fields": "id,name,username,instagram_business_account",
                },
            )
            return response.json()

    try:
        data = run_async(fetch())
    except Exception as exc:
        fail(str(exc))

    if data.get("error"):
        err = data["error"]
        fail(err.get("message", "Could not fetch asset"))

    print(color(f"Asset: {asset_id}", Colors.BOLD))
    print(json.dumps(data, indent=2, default=str))
