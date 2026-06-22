from __future__ import annotations

import argparse
import html
import json
import logging
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import httpx
from hermes_cli.colors import color, Colors

from plugins.platforms.meta.oauth import DEFAULT_SCOPES, MetaOAuthError

from ._helpers import (
    DEFAULT_TENANT,
    c,
    fail,
    get_app_credentials,
    get_env_value,
    get_meta_oauth,
    info,
    iso_timestamp,
    load_auth_json,
    load_meta_auth,
    remove_env_value,
    run_async,
    save_auth_json,
    save_env_value,
    save_meta_auth,
    success,
    token_expiry_status,
    warn,
)

logger = logging.getLogger(__name__)


def register(subparsers):
    auth_parser = subparsers.add_parser(
        "auth",
        help="Authenticate with Meta (Facebook / Instagram)",
    )
    auth_sub = auth_parser.add_subparsers(dest="auth_command", help="Auth subcommands")

    login = auth_sub.add_parser("login", help="Log in via Facebook OAuth")
    login.add_argument(
        "--scopes",
        default=None,
        help="Comma-separated OAuth scopes (default: messenger + instagram set)",
    )
    login.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Local port for OAuth callback (default: 8765)",
    )
    login.add_argument(
        "--no-browser",
        action="store_true",
        help="Print the OAuth URL instead of opening a browser",
    )
    login.set_defaults(func=_handle_login)

    status = auth_sub.add_parser("status", help="Show authentication status")
    status.add_argument(
        "--verbose",
        action="store_true",
        help="Show raw token debug information",
    )
    status.set_defaults(func=_handle_status)

    logout = auth_sub.add_parser("logout", help="Log out and clear tokens")
    logout.add_argument(
        "--yes",
        action="store_true",
        help="Skip confirmation prompt",
    )
    logout.set_defaults(func=_handle_logout)

    refresh = auth_sub.add_parser("refresh", help="Refresh long-lived user token")
    refresh.set_defaults(func=_handle_refresh)


def _handle_login(args: argparse.Namespace) -> None:
    if args.scopes:
        scopes = [s.strip() for s in args.scopes.split(",") if s.strip()]
    else:
        scopes = list(DEFAULT_SCOPES)

    oauth = get_meta_oauth()
    redirect_uri = f"http://localhost:{args.port}/callback"
    state = secrets.token_urlsafe(16)
    url = oauth.get_oauth_url(redirect_uri=redirect_uri, state=state, scopes=scopes)

    if args.no_browser:
        info("Open this URL in your browser:")
        print(url)
    else:
        opened = False
        try:
            opened = webbrowser.open(url)
        except Exception:
            pass
        if not opened:
            info("Could not open browser automatically. Open this URL:")
            print(url)

    data = _receive_callback(args.port, state)
    if data.get("error"):
        reason = data.get("error_reason", "")
        fail(f"OAuth error: {data['error']}" + (f" — {reason}" if reason else ""))

    code = data.get("code")
    if not code:
        fail("No authorization code received. If you are using --no-browser, complete the flow in your browser.")

    async def exchange():
        short = await oauth.exchange_code(code, redirect_uri)
        short_token = short.get("access_token")
        if not short_token:
            raise MetaOAuthError("No access_token in OAuth exchange response")
        long_result = await oauth.get_long_lived_token(short_token)
        user_token = long_result.get("access_token")
        expires_in = long_result.get("expires_in") or short.get("expires_in")
        if not user_token:
            raise MetaOAuthError("No long-lived token received")
        pages = await oauth.get_pages(user_token)
        return user_token, expires_in, pages

    try:
        user_token, expires_in, pages = run_async(exchange())
    except MetaOAuthError as exc:
        fail(str(exc))

    app_id, _, _ = get_app_credentials()
    expires_at = iso_timestamp(int(expires_in or 0)) if expires_in else ""

    meta = load_meta_auth()
    meta["app_id"] = app_id
    meta["long_lived_user_token"] = user_token
    meta["token_expires_at"] = expires_at
    meta["granted_scopes"] = scopes
    tenant = meta.setdefault("tenants", {}).setdefault(DEFAULT_TENANT, {})
    tenant_pages = tenant.setdefault("pages", {})
    for page in pages:
        pid = str(page.get("id", ""))
        if not pid:
            continue
        entry = tenant_pages.setdefault(pid, {})
        entry["name"] = page.get("name", "")
        entry["page_access_token"] = page.get("access_token", "")
        ig = page.get("instagram_business_account")
        if isinstance(ig, dict):
            entry["instagram_business_account_id"] = str(ig.get("id", ""))
    save_meta_auth(meta)

    if not get_env_value("META_APP_ID") and app_id:
        save_env_value("META_APP_ID", app_id)

    success(f"Authenticated with Meta app {app_id}.")
    status_text, _ = token_expiry_status(expires_at) if expires_at else ("no expiry", False)
    print(f"Token {status_text}")
    print(f"Connected Pages ({len(pages)}):")
    for page in pages:
        ig = page.get("instagram_business_account")
        ig_info = ""
        if isinstance(ig, dict) and ig.get("id"):
            ig_info = f" [Instagram: {ig['id']}]"
        print(f"  • {page.get('name', '')} ({page.get('id', '')}){ig_info}")


def _receive_callback(port: int, expected_state: str) -> dict:
    """Start a local HTTP server, capture the OAuth callback, return result dict."""
    result: dict = {"code": None, "error": None, "error_reason": ""}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            logger.debug(fmt, *args)

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return

            qs = parse_qs(parsed.query)
            code = qs.get("code", [None])[0]
            received_state = qs.get("state", [""])[0]
            error = qs.get("error", [None])[0]
            error_reason = qs.get("error_reason", [""])[0]

            if received_state and received_state != expected_state:
                result["error"] = "invalid_state"
                self._send_html(400, "Invalid state parameter. Try logging in again.")
                return

            result["code"] = code
            result["error"] = error
            result["error_reason"] = error_reason

            if error:
                body = f"Authorization failed: {html.escape(error)}. You can close this window."
                status = 400
            else:
                body = "Authorization successful. You can close this window."
                status = 200

            self._send_html(status, body)
            # Shut down the server so the CLI can continue.
            threading.Thread(target=self.server.shutdown, daemon=True).start()

        def _send_html(self, status: int, body: str):
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                (
                    "<!doctype html>"
                    "<html><head><title>meta OAuth</title></head>"
                    f"<body><p>{html.escape(body)}</p></body></html>"
                ).encode("utf-8")
            )

    server = HTTPServer(("localhost", port), Handler)
    info(f"Waiting for OAuth callback on http://localhost:{port}/callback ...")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return result


def _handle_status(args: argparse.Namespace) -> None:
    app_id, _, _ = get_app_credentials()
    meta = load_meta_auth()
    token = meta.get("long_lived_user_token", "")
    expires_at = meta.get("token_expires_at", "")
    scopes = meta.get("granted_scopes", [])
    pages = meta.get("tenants", {}).get(DEFAULT_TENANT, {}).get("pages", {})

    print(color("Meta authentication status", Colors.BOLD))
    print(f"  App ID:          {app_id or '(not configured)'}")
    print(f"  User token:      {'present' if token else 'missing'}")
    if expires_at:
        status, expired = token_expiry_status(expires_at)
        expiry_color = Colors.RED if expired else Colors.GREEN
        print(f"  Token expiry:    {color(status, expiry_color)}")
    else:
        print("  Token expiry:    unknown")
    print(f"  Granted scopes:  {', '.join(scopes) if scopes else '(unknown)'}")
    print(f"  Connected pages: {len(pages)}")
    for pid, pdata in pages.items():
        if not isinstance(pdata, dict):
            continue
        name = pdata.get("name", "")
        ig = pdata.get("instagram_business_account_id", "")
        line = f"    • {name or pid} ({pid})"
        if ig:
            line += f" [IG: {ig}]"
        print(line)

    if args.verbose and token and app_id:
        async def debug():
            oauth = get_meta_oauth()
            return await oauth.debug_token(token)

        try:
            debug_info = run_async(debug())
            print("\nRaw token debug:")
            print(json.dumps(debug_info, indent=2, sort_keys=True, default=str))
        except Exception as exc:
            warn(f"Could not debug token: {exc}")


def _handle_logout(args: argparse.Namespace) -> None:
    meta = load_meta_auth()
    token = meta.get("long_lived_user_token", "")

    if not args.yes:
        try:
            resp = input("Clear all stored Meta authentication? [y/N]: ")
        except (EOFError, KeyboardInterrupt):
            print()
            resp = "n"
        if resp.lower() not in ("y", "yes"):
            print("Logout cancelled.")
            return

    if token:
        try:
            run_async(_revoke_token(token))
        except Exception as exc:
            warn(f"Could not revoke token via Meta API: {exc}")

    auth = load_auth_json()
    auth.pop("meta", None)
    save_auth_json(auth)

    for key in (
        "META_PAGE_ID",
        "META_PAGE_ACCESS_TOKEN",
        "META_IG_BUSINESS_ACCOUNT_ID",
    ):
        remove_env_value(key)

    success("Logged out of Meta. Run 'meta auth login' to reconnect.")


async def _revoke_token(token: str) -> dict:
    url = "https://graph.facebook.com/v25.0/me/permissions"
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.delete(url, params={"access_token": token})
        data = response.json()
        if response.status_code >= 400 or data.get("error"):
            msg = data.get("error", {}).get("message", "revocation failed")
            raise RuntimeError(msg)
        return data


def _handle_refresh(args: argparse.Namespace) -> None:
    meta = load_meta_auth()
    token = meta.get("long_lived_user_token", "")
    if not token:
        fail("No stored user token. Run 'meta auth login'.")

    oauth = get_meta_oauth()

    async def do_refresh():
        result = await oauth.get_long_lived_token(token)
        new_token = result.get("access_token")
        expires_in = result.get("expires_in")
        if not new_token:
            raise MetaOAuthError("No access_token in refresh response")
        return new_token, expires_in

    try:
        new_token, expires_in = run_async(do_refresh())
    except MetaOAuthError as exc:
        fail(str(exc))

    expires_at = iso_timestamp(int(expires_in or 0)) if expires_in else ""
    meta["long_lived_user_token"] = new_token
    meta["token_expires_at"] = expires_at
    save_meta_auth(meta)

    success("Token refreshed.")
    status_text, _ = token_expiry_status(expires_at) if expires_at else ("no expiry", False)
    print(f"Token {status_text}")
