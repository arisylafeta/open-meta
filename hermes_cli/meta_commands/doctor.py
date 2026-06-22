from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone

import httpx
from hermes_cli.colors import color, Colors
from hermes_constants import get_hermes_dir, get_hermes_home

from ._helpers import (
    DEFAULT_TENANT,
    get_api_version,
    get_app_credentials,
    get_default_page_id,
    get_meta_oauth,
    get_tenant_pages,
    iso_timestamp,
    load_config,
    load_meta_auth,
    resolve_page_token,
    run_async,
    save_meta_auth,
    token_expiry_status,
)

logger = logging.getLogger(__name__)

REQUIRED_SCOPES = [
    "pages_show_list",
    "pages_manage_metadata",
    "pages_messaging",
    "pages_read_engagement",
]
OPTIONAL_SCOPES = ["instagram_basic", "instagram_manage_messages"]


def register(subparsers):
    doctor = subparsers.add_parser(
        "doctor",
        help="Run Meta platform diagnostics",
    )
    doctor_sub = doctor.add_subparsers(
        dest="doctor_command",
        help="Doctor subcommands",
    )

    run = doctor_sub.add_parser("run", help="Run diagnostic checks")
    run.add_argument(
        "--fix",
        action="store_true",
        help="Attempt automatic fixes where possible",
    )
    run.add_argument(
        "--output",
        choices=["text", "json", "markdown"],
        default="text",
        help="Output format",
    )
    run.set_defaults(func=_handle_run)


def _handle_run(args: argparse.Namespace) -> None:
    results = _run_checks(fix=args.fix)

    if args.output == "json":
        print(json.dumps(results, indent=2, default=str))
    elif args.output == "markdown":
        _print_markdown(results)
    else:
        _print_text(results)

    if any(r["status"] == "fail" for r in results):
        raise SystemExit(1)


def _run_checks(fix: bool) -> list[dict]:
    return [
        _check_app_credentials(),
        _check_verify_token(),
        _check_oauth_tokens(),
        _check_token_expiry(fix),
        _check_page_connected(),
        _check_instagram_connected(),
        _check_webhook_reachable(),
        _check_page_subscribed(fix),
        _check_app_mode(),
        _check_permissions(),
        _check_tunnel(),
    ]


def _check_app_credentials() -> dict:
    app_id, app_secret, _ = get_app_credentials()
    ok = bool(app_id and app_secret)
    return {
        "name": "Meta App credentials configured",
        "status": "pass" if ok else "fail",
        "message": (
            "App ID and App Secret are configured."
            if ok
            else "Set META_APP_ID and META_APP_SECRET in ~/.hermes/.env or config.yaml."
        ),
        "value": {"app_id": bool(app_id), "app_secret": bool(app_secret)},
    }


def _check_verify_token() -> dict:
    from hermes_cli.config import get_env_value

    verify = get_env_value("META_VERIFY_TOKEN") or ""
    if not verify:
        cfg = load_config()
        verify = str((cfg.get("meta") or {}).get("verify_token", ""))
    ok = bool(verify)
    return {
        "name": "Webhook verify token configured",
        "status": "pass" if ok else "fail",
        "message": (
            "Verify token is configured."
            if ok
            else "Set META_VERIFY_TOKEN to a random secret string."
        ),
        "value": {"verify_token": bool(verify)},
    }


def _check_oauth_tokens() -> dict:
    meta = load_meta_auth()
    token = meta.get("long_lived_user_token", "")
    ok = bool(token)
    return {
        "name": "OAuth tokens present",
        "status": "pass" if ok else "fail",
        "message": (
            "Long-lived user token is stored."
            if ok
            else "Run 'meta auth login' to obtain a user token."
        ),
        "value": {"has_token": ok},
    }


def _check_token_expiry(fix: bool) -> dict:
    meta = load_meta_auth()
    token = meta.get("long_lived_user_token", "")
    expires_at = meta.get("token_expires_at", "")

    if not token:
        return {
            "name": "Token not expired",
            "status": "fail",
            "message": "No token stored. Run 'meta auth login'.",
            "value": {"expires_at": expires_at},
        }

    if not expires_at:
        return {
            "name": "Token not expired",
            "status": "warn",
            "message": "Token expiry is unknown. Consider running 'meta auth refresh'.",
            "value": {"expires_at": None},
        }

    status, expired = token_expiry_status(expires_at)
    if not expired:
        return {
            "name": "Token not expired",
            "status": "pass",
            "message": status,
            "value": {"expires_at": expires_at},
        }

    if fix:
        try:
            _refresh_user_token()
            return {
                "name": "Token not expired",
                "status": "pass",
                "message": "Token was expired; auto-refreshed successfully.",
                "value": {"refreshed": True},
            }
        except Exception as exc:
            return {
                "name": "Token not expired",
                "status": "fail",
                "message": f"Token expired and auto-refresh failed: {exc}",
                "value": {"error": str(exc)},
            }

    return {
        "name": "Token not expired",
        "status": "fail",
        "message": f"{status}. Run 'meta auth refresh' or re-login.",
        "value": {"expires_at": expires_at},
    }


def _refresh_user_token() -> None:
    meta = load_meta_auth()
    token = meta.get("long_lived_user_token", "")
    if not token:
        raise RuntimeError("No token to refresh")
    oauth = get_meta_oauth()

    async def do_refresh():
        result = await oauth.get_long_lived_token(token)
        return result.get("access_token"), result.get("expires_in")

    new_token, expires_in = run_async(do_refresh())
    if not new_token:
        raise RuntimeError("No access_token in refresh response")

    meta["long_lived_user_token"] = new_token
    meta["token_expires_at"] = iso_timestamp(int(expires_in or 0))
    save_meta_auth(meta)


def _check_page_connected() -> dict:
    tenant_pages = get_tenant_pages(DEFAULT_TENANT)
    has_token = any(p.get("page_access_token") for p in tenant_pages.values())
    env_page = bool(get_default_page_id() and resolve_page_token())
    ok = has_token or env_page
    return {
        "name": "At least one Page connected",
        "status": "pass" if ok else "fail",
        "message": (
            f"{len(tenant_pages)} page(s) connected."
            if ok
            else "No connected Pages. Run 'meta pages connect <page_id>'."
        ),
        "value": {"pages": len(tenant_pages)},
    }


def _check_instagram_connected() -> dict:
    tenant_pages = get_tenant_pages(DEFAULT_TENANT)
    ig_id = next(
        (
            p.get("instagram_business_account_id")
            for p in tenant_pages.values()
            if p.get("instagram_business_account_id")
        ),
        None,
    )
    ok = bool(ig_id)
    return {
        "name": "Instagram account connected",
        "status": "pass" if ok else "warn",
        "message": (
            f"Instagram account {ig_id} is linked."
            if ok
            else "No Instagram Business Account linked. Skip if you only use Messenger."
        ),
        "value": {"instagram_business_account_id": ig_id},
    }


def _check_webhook_reachable() -> dict:
    cfg = load_config()
    meta = cfg.get("meta") or {}
    host = str(meta.get("webhook_host", "0.0.0.0"))
    port = int(meta.get("webhook_port", "8091"))
    path = str(meta.get("webhook_path", "/meta/webhook"))
    if host == "0.0.0.0":
        host = "localhost"
    url = f"http://{host}:{port}{path}"

    try:
        response = httpx.get(url, timeout=5.0)
        ok = response.status_code in (200, 401, 403, 404)
    except Exception as exc:
        return {
            "name": "Webhook endpoint reachable",
            "status": "fail",
            "message": f"Could not reach {url}: {exc}. Start 'meta messages listen' or the gateway.",
            "value": {"url": url, "error": str(exc)},
        }

    return {
        "name": "Webhook endpoint reachable",
        "status": "pass" if ok else "fail",
        "message": f"Webhook endpoint responded with HTTP {response.status_code} at {url}.",
        "value": {"url": url, "status_code": response.status_code},
    }


def _check_page_subscribed(fix: bool) -> dict:
    page_id = get_default_page_id()
    if not page_id:
        tenant_pages = get_tenant_pages(DEFAULT_TENANT)
        if tenant_pages:
            page_id = next(iter(tenant_pages))
    token = resolve_page_token(page_id) if page_id else None

    if not page_id or not token:
        return {
            "name": "Page subscribed to webhooks",
            "status": "fail",
            "message": "No connected Page to check. Run 'meta pages connect <page_id>'.",
            "value": {"page_id": page_id},
        }

    oauth = get_meta_oauth()

    async def fetch():
        return await oauth.get_page_subscriptions(page_id, token)

    try:
        result = run_async(fetch())
    except Exception as exc:
        return {
            "name": "Page subscribed to webhooks",
            "status": "fail",
            "message": f"Could not fetch subscriptions: {exc}",
            "value": {"error": str(exc)},
        }

    subscribed = bool(result.get("data"))
    if subscribed:
        return {
            "name": "Page subscribed to webhooks",
            "status": "pass",
            "message": f"Page {page_id} has active webhook subscriptions.",
            "value": {"page_id": page_id, "subscriptions": result.get("data")},
        }

    if fix:
        try:
            run_async(
                oauth.subscribe_page_to_webhooks(
                    page_id,
                    token,
                    ["messages", "messaging_postbacks", "message_deliveries", "message_reads"],
                )
            )
            return {
                "name": "Page subscribed to webhooks",
                "status": "pass",
                "message": f"Page {page_id} was not subscribed; re-subscribed automatically.",
                "value": {"page_id": page_id, "fixed": True},
            }
        except Exception as exc:
            return {
                "name": "Page subscribed to webhooks",
                "status": "fail",
                "message": f"Page {page_id} is not subscribed and auto-fix failed: {exc}",
                "value": {"page_id": page_id, "error": str(exc)},
            }

    return {
        "name": "Page subscribed to webhooks",
        "status": "fail",
        "message": f"Page {page_id} is not subscribed to webhooks. Run 'meta webhooks register {page_id}'.",
        "value": {"page_id": page_id},
    }


def _check_app_mode() -> dict:
    app_id, app_secret, _ = get_app_credentials()
    if not app_id or not app_secret:
        return {
            "name": "App mode (Development or Live)",
            "status": "warn",
            "message": "Cannot determine app mode without credentials.",
            "value": {},
        }

    app_token = f"{app_id}|{app_secret}"
    api_version = get_api_version()
    url = f"https://graph.facebook.com/{api_version}/{app_id}"

    async def fetch():
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, params={"access_token": app_token})
            return response.json()

    try:
        data = run_async(fetch())
    except Exception as exc:
        return {
            "name": "App mode (Development or Live)",
            "status": "warn",
            "message": f"Could not fetch app mode: {exc}",
            "value": {"error": str(exc)},
        }

    if data.get("error"):
        return {
            "name": "App mode (Development or Live)",
            "status": "warn",
            "message": f"Could not determine app mode: {data['error'].get('message', 'unknown')}",
            "value": {"error": data["error"]},
        }

    mode = data.get("type", "unknown")
    return {
        "name": "App mode (Development or Live)",
        "status": "pass",
        "message": f"App mode resolved as '{mode}'. Switch to Live in the Meta App Dashboard before production.",
        "value": {"mode": mode},
    }


def _check_permissions() -> dict:
    meta = load_meta_auth()
    token = meta.get("long_lived_user_token", "")
    if not token:
        return {
            "name": "Required permissions granted",
            "status": "fail",
            "message": "No user token available to inspect permissions.",
            "value": {"granted": []},
        }

    oauth = get_meta_oauth()

    async def fetch():
        return await oauth.debug_token(token)

    try:
        data = run_async(fetch())
    except Exception as exc:
        return {
            "name": "Required permissions granted",
            "status": "warn",
            "message": f"Could not inspect permissions: {exc}",
            "value": {"error": str(exc)},
        }

    granted = data.get("data", {}).get("scopes", []) or []
    missing = [scope for scope in REQUIRED_SCOPES if scope not in granted]
    ok = not missing
    return {
        "name": "Required permissions granted",
        "status": "pass" if ok else "fail",
        "message": (
            "All required permissions are granted."
            if ok
            else f"Missing permissions: {', '.join(missing)}. Re-run 'meta auth login' and approve all requested scopes."
        ),
        "value": {"granted": granted, "missing": missing},
    }


def _check_tunnel() -> dict:
    try:
        response = httpx.get("http://127.0.0.1:4040/api/tunnels", timeout=3.0)
        data = response.json()
        tunnels = data.get("tunnels", [])
        public_urls = [t.get("public_url", "") for t in tunnels]
        ok = bool(public_urls)
        return {
            "name": "ngrok tunnel running",
            "status": "pass" if ok else "warn",
            "message": (
                f"ngrok tunnel active: {public_urls[0]}"
                if ok
                else "No ngrok tunnel detected. Run 'meta tunnel start' if webhooks need a public URL."
            ),
            "value": {"urls": public_urls},
        }
    except Exception:
        return {
            "name": "ngrok tunnel running",
            "status": "warn",
            "message": "ngrok tunnel not detected. Run 'meta tunnel start' if webhooks need a public URL.",
            "value": {"urls": []},
        }


def _status_emoji(status: str) -> str:
    return {"pass": "✅", "fail": "❌", "warn": "⚠️"}.get(status, "❓")


def _print_text(results: list[dict]) -> None:
    print(color("meta doctor", Colors.BOLD))
    for check in results:
        emoji = _status_emoji(check["status"])
        print(f"{emoji} {check['name']}: {check['message']}")


def _print_markdown(results: list[dict]) -> None:
    print("# meta doctor report\n")
    print("| Check | Status | Message |")
    print("|-------|--------|---------|")
    for check in results:
        name = check["name"].replace("|", "\\|")
        status = check["status"]
        message = check["message"].replace("|", "\\|")
        print(f"| {name} | {status} | {message} |")
