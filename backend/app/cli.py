"""Command line: ``app serve``, ``app openapi`` + commands contributed by plugins
(``Plugin(cli_commands=[CliCommand(...)])``: ``app create-user`` (auth), ``app catalog-check``
(observations), later ``app seed-demo``, ``app export``, ``app backup`` ...). Never edit this file for new
commands."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from app import __version__
from app.plugins import CliContext, Registry


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from app.config import get_settings

    settings = get_settings()
    host = args.host or settings.host
    port = args.port or settings.port
    log_level = settings.log_level.lower()
    if args.reload:
        uvicorn.run("app.main:create_app", factory=True, host=host, port=port, reload=True, log_level=log_level)
    else:
        from app.main import create_app

        uvicorn.run(create_app(settings), host=host, port=port, log_level=log_level)
    return 0


def _openapi(args: argparse.Namespace) -> int:
    from app.main import create_app

    text = json.dumps(create_app().openapi(), ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


def build_parser(registry: Registry) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="app", description="Gesundheitsakte")
    parser.add_argument("--version", action="version", version=f"gesundheitsakte {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Server starten (API + gebautes Frontend)")
    serve.add_argument("--reload", action="store_true", help="Neu laden bei Codeänderungen (Entwicklung)")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.set_defaults(handler=_serve)

    openapi = sub.add_parser("openapi", help="OpenAPI-Schema als JSON ausgeben (Frontend-Codegen)")
    openapi.add_argument("--output", "-o", default=None)
    openapi.set_defaults(handler=_openapi)

    for name, command in sorted(registry.cli_commands.items()):
        command_parser = sub.add_parser(name, help=command.help)
        if command.configure is not None:
            command.configure(command_parser)
        command_parser.set_defaults(plugin_command=name)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    from app.config import get_settings

    registry = Registry.discover()
    args = build_parser(registry).parse_args(argv)
    name = getattr(args, "plugin_command", None)
    if name is None:
        return int(args.handler(args) or 0)
    from app.config import configure_logging

    settings = get_settings()
    configure_logging(settings.log_level)  # plugin commands log through the app's format (no fallback handler)
    ctx = CliContext(settings=settings, registry=registry)
    try:
        return int(registry.cli_commands[name].run(args, ctx) or 0)
    finally:
        if ctx._db is not None:
            ctx._db.dispose()


if __name__ == "__main__":
    sys.exit(main())
