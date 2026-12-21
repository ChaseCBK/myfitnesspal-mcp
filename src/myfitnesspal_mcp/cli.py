import argparse
import logging
import sys

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="myfitnesspal-mcp",
        description="MCP server for MyFitnessPal (stdio by default).",
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=["serve", "auth"],
        default="serve",
        help="serve (default) or auth to connect your MyFitnessPal account",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="with auth: report whether the saved session works, without prompting",
    )
    parser.add_argument(
        "--clipboard",
        action="store_true",
        help="with auth: wait for the session cookie on the clipboard (macOS) "
        "instead of prompting for a paste",
    )
    parser.add_argument(
        "--http",
        action="store_true",
        help="serve over streamable HTTP instead of stdio",
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="HTTP bind host (default 127.0.0.1)"
    )
    parser.add_argument(
        "--port", type=int, default=8484, help="HTTP port (default 8484)"
    )
    return parser


def serve_http(host: str, port: int) -> None:
    import uvicorn

    from . import config, http_app, seed
    from .server import mcp

    token = config.header_token()
    if host not in LOOPBACK_HOSTS and not token:
        raise SystemExit(
            f"Refusing to serve on {host} without MCP_HEADER_TOKEN; "
            "set it or bind 127.0.0.1."
        )
    try:
        seed.seed_from_env()
    except Exception as exc:
        # Seeding must never keep the server down; the message is dropped in
        # case it quotes the cookie.
        logging.getLogger(__name__).error(
            "Seeding from MFP_SEED_COOKIE failed with %s; serving anyway",
            type(exc).__name__,
        )
    app = http_app.build_http_app(
        mcp, host=host, token=token, allowed_hosts=config.allowed_hosts()
    )
    uvicorn.run(app, host=host, port=port, log_level="warning")


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()

    if args.check and args.command != "auth":
        parser.error("--check only applies to the auth command")
    if args.clipboard and (args.command != "auth" or args.check):
        parser.error("--clipboard only applies to the auth command, without --check")

    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)

    if args.command == "auth":
        from .auth_command import run_auth_flow, run_check

        if args.check:
            raise SystemExit(run_check())
        raise SystemExit(run_auth_flow(clipboard=args.clipboard))

    if args.http:
        serve_http(args.host, args.port)
        return

    from .server import mcp

    mcp.run()


if __name__ == "__main__":
    main()
