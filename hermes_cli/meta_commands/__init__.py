"""Meta CLI command modules."""

from __future__ import annotations


def register_commands(subparsers):
    from .auth import register as register_auth
    from .assets import register as register_assets
    from .pages import register as register_pages
    from .instagram import register as register_instagram
    from .webhooks import register as register_webhooks
    from .messages import register as register_messages
    from .doctor import register as register_doctor
    from .tunnel import register as register_tunnel

    register_auth(subparsers)
    register_assets(subparsers)
    register_pages(subparsers)
    register_instagram(subparsers)
    register_webhooks(subparsers)
    register_messages(subparsers)
    register_doctor(subparsers)
    register_tunnel(subparsers)
