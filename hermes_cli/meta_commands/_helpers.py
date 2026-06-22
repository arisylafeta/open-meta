from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from hermes_cli.colors import color, Colors
from hermes_cli.config import (
    get_env_value,
    load_config,
    remove_env_value,
    save_config,
    save_env_value,
)
from hermes_constants import get_config_path, get_env_path, get_hermes_home
from plugins.platforms.meta.oauth import DEFAULT_SCOPES, MetaOAuth

logger = logging.getLogger(__name__)

DEFAULT_TENANT = "default"


def c(text: str, *codes) -> str:
    """Colorize text when appropriate."""
    return color(text, *codes)


def fail(message: str) -> None:
    """Print an error and exit."""
    print(c(f"Error: {message}", Colors.RED), file=sys.stderr)
    sys.exit(1)


def warn(message: str) -> None:
    """Print a warning."""
    print(c(f"Warning: {message}", Colors.YELLOW), file=os.sys.stderr)


def success(message: str) -> None:
    """Print a success message."""
    print(c(message, Colors.GREEN))


def info(message: str) -> None:
    """Print an info message."""
    print(c(message, Colors.CYAN))


# ---------------------------------------------------------------------------
# Auth.json helpers
# ---------------------------------------------------------------------------


def _auth_json_path() -> Path:
    return get_hermes_home() / "auth.json"


def load_auth_json() -> dict[str, Any]:
    """Load ~/.hermes/auth.json (or empty dict)."""
    path = _auth_json_path()
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("Failed to read auth.json: %s", e)
        return {}


def save_auth_json(data: dict[str, Any]) -> None:
    """Atomically write ~/.hermes/auth.json with 0600 permissions."""
    path = _auth_json_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)


def load_meta_auth() -> dict[str, Any]:
    return load_auth_json().get("meta", {}) or {}


def save_meta_auth(meta: dict[str, Any]) -> None:
    auth = load_auth_json()
    auth["meta"] = meta
    save_auth_json(auth)


# ---------------------------------------------------------------------------
# Credentials / OAuth helpers
# ---------------------------------------------------------------------------


def get_app_credentials() -> tuple[str, str, str]:
    """Return (app_id, app_secret, verify_token) from env or config.yaml."""
    app_id = (get_env_value("META_APP_ID") or "").strip()
    app_secret = (get_env_value("META_APP_SECRET") or "").strip()
    verify = (get_env_value("META_VERIFY_TOKEN") or "").strip()

    if not app_id or not app_secret or not verify:
        cfg = load_config()
        meta = cfg.get("meta") if isinstance(cfg.get("meta"), dict) else {}
        app_id = app_id or str(meta.get("app_id", "")).strip()
        app_secret = app_secret or str(meta.get("app_secret", "")).strip()
        verify = verify or str(meta.get("verify_token", "")).strip()

    return app_id, app_secret, verify


def get_api_version(cfg: dict[str, Any] | None = None) -> str:
    if cfg is None:
        cfg = load_config()
    return os.environ.get("META_API_VERSION") or str(
        (cfg.get("meta") or {}).get("api_version", "v25.0")
    )


def get_meta_oauth(api_version: str | None = None) -> MetaOAuth:
    app_id, app_secret, _ = get_app_credentials()
    if not app_id or not app_secret:
        fail(
            "Meta app credentials not configured. Set META_APP_ID and "
            "META_APP_SECRET in ~/.hermes/.env or config.yaml."
        )
    if api_version is None:
        api_version = get_api_version() or "v25.0"
    return MetaOAuth(app_id=app_id, app_secret=app_secret, api_version=api_version)


def run_async(coro: Any) -> Any:
    """Run an async coroutine from synchronous CLI code."""
    try:
        return asyncio.run(coro)
    except RuntimeError as exc:
        if "asyncio.run() cannot be called from a running event loop" in str(exc):
            loop = asyncio.get_event_loop()
            return loop.run_until_complete(coro)
        raise


# ---------------------------------------------------------------------------
# Page / tenant helpers
# ---------------------------------------------------------------------------


def get_default_page_id() -> str:
    return (get_env_value("META_PAGE_ID") or "").strip()


def resolve_page_token(page_id: str | None = None, tenant_id: str = DEFAULT_TENANT) -> str | None:
    page_id = (page_id or get_default_page_id()).strip()
    if not page_id:
        return None
    auth = load_meta_auth()
    token = (
        (auth.get("tenants", {}).get(tenant_id, {}).get("pages", {}).get(page_id, {}) or {})
        .get("page_access_token")
    )
    if token:
        return token
    return get_env_value("META_PAGE_ACCESS_TOKEN")


def resolve_ig_account_id(page_id: str | None = None, tenant_id: str = DEFAULT_TENANT) -> str | None:
    page_id = (page_id or get_default_page_id()).strip()
    if not page_id:
        return None
    auth = load_meta_auth()
    return (
        (auth.get("tenants", {}).get(tenant_id, {}).get("pages", {}).get(page_id, {}) or {})
        .get("instagram_business_account_id")
    )


def store_page_in_auth(
    page_id: str,
    page_token: str,
    name: str = "",
    instagram_business_account_id: str = "",
    tenant_id: str = DEFAULT_TENANT,
) -> None:
    meta = load_meta_auth()
    tenant = meta.setdefault("tenants", {}).setdefault(tenant_id, {})
    pages = tenant.setdefault("pages", {})
    entry = pages.setdefault(page_id, {})
    entry["page_access_token"] = page_token
    if name:
        entry["name"] = name
    if instagram_business_account_id:
        entry["instagram_business_account_id"] = instagram_business_account_id
    save_meta_auth(meta)


def get_tenant_pages(tenant_id: str = DEFAULT_TENANT) -> dict[str, dict[str, Any]]:
    auth = load_meta_auth()
    tenant = auth.get("tenants", {}).get(tenant_id, {})
    pages = tenant.get("pages", {})
    result: dict[str, dict[str, Any]] = {}
    for pid, pdata in pages.items():
        if isinstance(pdata, dict):
            result[pid] = {
                "name": pdata.get("name", ""),
                "page_access_token": pdata.get("page_access_token", ""),
                "instagram_business_account_id": pdata.get(
                    "instagram_business_account_id", ""
                ),
                "enabled_channels": pdata.get("enabled_channels", ["messenger"]),
            }
    return result


def _redact_page_dict(page: dict) -> dict:
    """Return a copy of a page dict with access_token redacted."""
    redacted = dict(page)
    redacted.pop("access_token", None)
    return redacted


# ---------------------------------------------------------------------------
# Config.yaml helpers
# ---------------------------------------------------------------------------


def set_page_config(
    page_id: str,
    page_token: str,
    name: str = "",
    instagram_business_account_id: str = "",
    alias: str | None = None,
) -> None:
    """Persist a connected page to .env and config.yaml."""
    save_env_value("META_PAGE_ID", page_id)
    save_env_value("META_PAGE_ACCESS_TOKEN", page_token)
    if instagram_business_account_id:
        save_env_value("META_IG_BUSINESS_ACCOUNT_ID", instagram_business_account_id)

    cfg = load_config()
    meta = cfg.setdefault("meta", {})
    if not isinstance(meta, dict):
        meta = cfg["meta"] = {}

    pages = meta.setdefault("pages", {})
    pages[page_id] = {
        "name": alias or name or page_id,
    }
    if instagram_business_account_id:
        pages[page_id]["instagram_business_account_id"] = instagram_business_account_id

    meta["page_id"] = page_id
    meta["page_access_token"] = page_token
    if instagram_business_account_id:
        meta["instagram_business_account_id"] = instagram_business_account_id
    save_config(cfg)


def remove_page_config(page_id: str) -> None:
    """Remove a connected page from .env and config.yaml."""
    if (get_env_value("META_PAGE_ID") or "").strip() == page_id:
        remove_env_value("META_PAGE_ID")
        remove_env_value("META_PAGE_ACCESS_TOKEN")
        remove_env_value("META_IG_BUSINESS_ACCOUNT_ID")

    cfg = load_config()
    meta = cfg.get("meta")
    if isinstance(meta, dict):
        pages = meta.get("pages")
        if isinstance(pages, dict) and page_id in pages:
            del pages[page_id]
        if str(meta.get("page_id", "")).strip() == page_id:
            meta.pop("page_id", None)
            meta.pop("page_access_token", None)
            meta.pop("instagram_business_account_id", None)
        save_config(cfg)


def merge_meta_config(updates: dict[str, Any]) -> None:
    cfg = load_config()
    meta = cfg.setdefault("meta", {})
    if not isinstance(meta, dict):
        meta = cfg["meta"] = {}
    _deep_merge(meta, updates)
    save_config(cfg)


def _deep_merge(base: dict[str, Any], updates: dict[str, Any]) -> None:
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


# ---------------------------------------------------------------------------
# Date / token helpers
# ---------------------------------------------------------------------------


def iso_timestamp(offset_seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)).isoformat()


def token_expiry_status(expires_at: str) -> tuple[str, bool]:
    """Return (human status, is_expired)."""
    try:
        dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        if dt < now:
            return f"expired {expires_at}", True
        remaining = dt - now
        days = remaining.days
        if days > 0:
            return f"expires in {days} day(s) ({expires_at})", False
        hours = remaining.seconds // 3600
        return f"expires in {hours} hour(s) ({expires_at})", False
    except (ValueError, TypeError):
        return f"unknown expiry ({expires_at})", True


def get_default_scopes() -> list[str]:
    return list(DEFAULT_SCOPES)
