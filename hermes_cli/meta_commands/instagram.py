from __future__ import annotations

import argparse
import json
import logging

from hermes_cli.colors import color, Colors
from hermes_cli.config import load_config, remove_env_value, save_config

from ._helpers import (
    DEFAULT_TENANT,
    c,
    fail,
    get_default_page_id,
    get_tenant_pages,
    load_meta_auth,
    resolve_page_token,
    save_meta_auth,
    set_page_config,
    success,
)

logger = logging.getLogger(__name__)


def register(subparsers):
    ig = subparsers.add_parser(
        "instagram",
        help="Manage Instagram Business Accounts",
    )
    ig_sub = ig.add_subparsers(
        dest="ig_command",
        help="Instagram subcommands",
    )

    list_cmd = ig_sub.add_parser("list", help="List linked Instagram accounts")
    list_cmd.add_argument("--json", action="store_true", help="Output as JSON")
    list_cmd.set_defaults(func=_handle_list)

    connect = ig_sub.add_parser("connect", help="Connect an Instagram Business Account")
    connect.add_argument("ig_account_id", help="Instagram Business Account ID")
    connect.add_argument(
        "--page",
        default=None,
        help="Linked Facebook Page ID (default: connected page)",
    )
    connect.add_argument("--name", default=None, help="Alias/name")
    connect.set_defaults(func=_handle_connect)

    disconnect = ig_sub.add_parser(
        "disconnect",
        help="Disconnect an Instagram Business Account",
    )
    disconnect.add_argument("ig_account_id", help="Instagram Business Account ID")
    disconnect.add_argument(
        "--yes",
        action="store_true",
        help="Skip confirmation prompt",
    )
    disconnect.set_defaults(func=_handle_disconnect)


def _fetch_pages() -> list[dict]:
    from .pages import _fetch_pages as fetch_pages

    return fetch_pages()


def _handle_list(args: argparse.Namespace) -> None:
    pages = _fetch_pages()
    items = []
    for page in pages:
        ig = page.get("instagram_business_account")
        if isinstance(ig, dict) and ig.get("id"):
            items.append(
                {
                    "instagram_account_id": ig.get("id"),
                    "page_id": page.get("id"),
                    "page_name": page.get("name", ""),
                }
            )

    if args.json:
        print(json.dumps(items, indent=2))
        return

    print(color("Instagram Business Accounts", Colors.BOLD))
    if not items:
        print("No Instagram accounts linked to managed Pages.")
        return
    for item in items:
        print(
            f"  • {item['instagram_account_id']} "
            f"(via {item['page_name']} / {item['page_id']})"
        )


def _handle_connect(args: argparse.Namespace) -> None:
    ig_id = args.ig_account_id.strip()
    page_id = (args.page or get_default_page_id()).strip()
    if not page_id:
        fail(
            "No linked Page specified. Use --page PAGE_ID or connect a Page first."
        )

    token = resolve_page_token(page_id)
    if not token:
        fail(f"No access token for page {page_id}. Connect the Page first.")

    pages = _fetch_pages()
    page_info = None
    for page in pages:
        if str(page.get("id", "")) == page_id:
            page_info = page
            break

    if not page_info:
        fail(f"Page {page_id} not found in your Meta accounts.")

    ig = page_info.get("instagram_business_account")
    linked_ig_id = str(ig.get("id", "")) if isinstance(ig, dict) else ""
    if linked_ig_id != ig_id:
        fail(
            f"Instagram account {ig_id} is not linked to Page {page_id}. "
            f"Page reports linked IG: {linked_ig_id or 'none'}."
        )

    alias = args.name or page_info.get("name", "")
    set_page_config(
        page_id=page_id,
        page_token=token,
        name=page_info.get("name", ""),
        instagram_business_account_id=ig_id,
        alias=alias,
    )
    success(f"Connected Instagram account {ig_id} via Page {page_id}.")


def _handle_disconnect(args: argparse.Namespace) -> None:
    ig_id = args.ig_account_id.strip()

    auth = load_meta_auth()
    pages = auth.get("tenants", {}).get(DEFAULT_TENANT, {}).get("pages", {})
    page_id = None
    page_name = ""
    for pid, pdata in pages.items():
        if isinstance(pdata, dict) and pdata.get("instagram_business_account_id") == ig_id:
            page_id = pid
            page_name = pdata.get("name", "")
            break

    if not page_id:
        fail(f"Instagram account {ig_id} not found in stored config.")

    if not args.yes:
        try:
            resp = input(f"Disconnect Instagram account {ig_id}? [y/N]: ")
        except (EOFError, KeyboardInterrupt):
            print()
            resp = "n"
        if resp.lower() not in ("y", "yes"):
            print("Cancelled.")
            return

    # Remove from auth.json
    pages[page_id]["instagram_business_account_id"] = ""
    save_meta_auth(auth)

    # Remove from config.yaml
    cfg = load_config()
    meta = cfg.get("meta")
    if isinstance(meta, dict):
        page_cfg = meta.get("pages", {}).get(page_id)
        if isinstance(page_cfg, dict):
            page_cfg.pop("instagram_business_account_id", None)
        if str(meta.get("page_id", "")) == page_id:
            meta.pop("instagram_business_account_id", None)
        save_config(cfg)

    # Remove env var only if it matches
    from hermes_cli.config import get_env_value

    if (get_env_value("META_IG_BUSINESS_ACCOUNT_ID") or "").strip() == ig_id:
        remove_env_value("META_IG_BUSINESS_ACCOUNT_ID")

    success(f"Disconnected Instagram account {ig_id} from Page {page_name or page_id}.")
