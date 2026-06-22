#!/usr/bin/env python3
"""meta — Open Meta CLI for Meta (Facebook Messenger + Instagram) channel management."""

from __future__ import annotations

import argparse
import sys


def main():
    parser = argparse.ArgumentParser(
        prog="meta",
        description="Open Meta CLI for Meta (Facebook Messenger + Instagram) channel management",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Register subcommands from meta_commands package
    from hermes_cli.meta_commands import register_commands

    register_commands(subparsers)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    # Dispatch to command handler
    if hasattr(args, "func"):
        args.func(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
