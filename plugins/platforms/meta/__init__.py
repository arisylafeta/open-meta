"""
Meta platform plugin for Hermes Agent.

Supports Facebook Messenger and Instagram DMs through a single MetaAdapter
that uses Meta's Graph API for both inbound webhooks and outbound messages.

Register via the plugin system's ``register(ctx)`` entry point.
"""

from .adapter import register, check_meta_requirements, MetaAdapter

__all__ = ["register", "check_meta_requirements", "MetaAdapter"]
