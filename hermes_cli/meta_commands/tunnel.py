from __future__ import annotations

import argparse
import logging
import os
import shutil
import signal
import subprocess
import time

import httpx
from hermes_cli.colors import color, Colors
from hermes_constants import get_hermes_home

from ._helpers import fail, info, success, warn

logger = logging.getLogger(__name__)

NGROK_API = "http://127.0.0.1:4040/api/tunnels"


def register(subparsers):
    tunnel = subparsers.add_parser(
        "tunnel",
        help="Manage webhook tunnels (ngrok)",
    )
    tunnel_sub = tunnel.add_subparsers(
        dest="tunnel_command",
        help="Tunnel subcommands",
    )

    start = tunnel_sub.add_parser(
        "start",
        help="Start a tunnel to the local webhook port",
    )
    start.add_argument(
        "--port",
        type=int,
        default=None,
        help="Local webhook port (default: config or 8091)",
    )
    start.add_argument(
        "--provider",
        choices=["ngrok", "cloudflare", "localtunnel"],
        default="ngrok",
        help="Tunnel provider (currently only ngrok is supported)",
    )
    start.set_defaults(func=_handle_start)

    status = tunnel_sub.add_parser("status", help="Show active tunnel URL")
    status.set_defaults(func=_handle_status)

    stop = tunnel_sub.add_parser("stop", help="Stop the tunnel")
    stop.set_defaults(func=_handle_stop)


def _resolve_port(args_port: int | None) -> int:
    if args_port:
        return args_port
    from hermes_cli.config import get_env_value

    env_port = get_env_value("META_WEBHOOK_PORT")
    if env_port:
        return int(env_port)

    from ._helpers import load_config

    cfg = load_config()
    port = (cfg.get("meta") or {}).get("webhook_port")
    if port:
        return int(port)

    return 8091


def _find_ngrok() -> str | None:
    return shutil.which("ngrok")


def _save_tunnel_pid(pid: int) -> None:
    pidfile = get_hermes_home() / "ngrok.pid"
    pidfile.write_text(str(pid), encoding="utf-8")


def _read_tunnel_pid() -> int | None:
    pidfile = get_hermes_home() / "ngrok.pid"
    if pidfile.exists():
        try:
            return int(pidfile.read_text(encoding="utf-8").strip())
        except ValueError:
            return None
    return None


def _print_tunnels(tunnels: list[dict]) -> None:
    for tunnel in tunnels:
        public_url = tunnel.get("public_url", "")
        addr = tunnel.get("config", {}).get("addr", "")
        print(f"  {public_url} -> {addr}")


def _handle_start(args: argparse.Namespace) -> None:
    provider = args.provider
    if provider != "ngrok":
        fail(
            f"Tunnel provider '{provider}' is not yet implemented by meta. "
            "Use --provider ngrok."
        )

    binary = _find_ngrok()
    if not binary:
        fail(
            "ngrok not found in PATH. Install it from https://ngrok.com/download "
            "and authenticate with 'ngrok config add-authtoken TOKEN'."
        )

    port = _resolve_port(args.port)

    # If ngrok is already running, report its tunnels.
    try:
        response = httpx.get(NGROK_API, timeout=3.0)
        if response.status_code == 200:
            data = response.json()
            if data.get("tunnels"):
                print(color("Active ngrok tunnels", Colors.BOLD))
                _print_tunnels(data["tunnels"])
                info("ngrok is already running.")
                return
    except Exception:
        pass

    info(f"Starting ngrok tunnel to http://localhost:{port} ...")
    proc = subprocess.Popen(
        [binary, "http", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    for _ in range(30):
        try:
            response = httpx.get(NGROK_API, timeout=2.0)
            data = response.json()
            if data.get("tunnels"):
                print(color("Active ngrok tunnels", Colors.BOLD))
                _print_tunnels(data["tunnels"])
                success("ngrok tunnel started.")
                _save_tunnel_pid(proc.pid)
                return
        except Exception:
            pass
        time.sleep(1)

    fail("ngrok started but did not expose a tunnel URL within 30 seconds.")


def _handle_status(args: argparse.Namespace) -> None:
    try:
        response = httpx.get(NGROK_API, timeout=3.0)
        data = response.json()
        tunnels = data.get("tunnels", [])
        if tunnels:
            print(color("Active ngrok tunnels", Colors.BOLD))
            _print_tunnels(tunnels)
        else:
            print("ngrok is running but no tunnels are exposed.")
    except Exception as exc:
        fail(f"No ngrok tunnel detected: {exc}")


def _handle_stop(args: argparse.Namespace) -> None:
    pid = _read_tunnel_pid()
    stopped = False

    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
            stopped = True
        except ProcessLookupError:
            pass
        except PermissionError as exc:
            warn(f"Permission denied stopping ngrok process {pid}: {exc}")

    # Fallback: try to terminate any ngrok http tunnel process.
    if not stopped:
        try:
            subprocess.run(
                ["pkill", "-f", "ngrok http"],
                check=False,
                capture_output=True,
            )
            stopped = True
        except FileNotFoundError:
            pass

    pidfile = get_hermes_home() / "ngrok.pid"
    if pidfile.exists():
        pidfile.unlink()

    success("ngrok tunnel stopped.")
