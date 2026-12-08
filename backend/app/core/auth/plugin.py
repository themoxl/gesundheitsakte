from __future__ import annotations

import argparse
import getpass
import sys

from app.core.auth import models, service
from app.core.auth.api import router
from app.plugins import CliCommand, CliContext, Plugin


def _configure_create_user(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--username", required=True)
    parser.add_argument("--role", choices=("admin", "member"), default="admin")
    parser.add_argument("--display-name", default="")
    parser.add_argument("--password-stdin", action="store_true", help="read the password from stdin")


def _create_user(args: argparse.Namespace, ctx: CliContext) -> int:
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Passwort: ")
        if password != getpass.getpass("Passwort wiederholen: "):
            print("Passwörter stimmen nicht überein.", file=sys.stderr)
            return 1
    if len(password) < service.MIN_PASSWORD_LENGTH:
        print(f"Passwort zu kurz (mindestens {service.MIN_PASSWORD_LENGTH} Zeichen).", file=sys.stderr)
        return 1
    with ctx.session() as session:
        if service.get_user_by_username(session, args.username) is not None:
            print("Benutzername existiert bereits.", file=sys.stderr)
            return 1
        service.create_user(session, args.username, password, role=args.role, display_name=args.display_name)
        session.commit()
    print(f"Benutzer {args.username!r} ({args.role}) angelegt.")
    return 0


plugin = Plugin(
    name="auth",
    router=router,
    models=models,
    cli_commands=[
        CliCommand(
            name="create-user",
            help="Konto anlegen (Passwort wird abgefragt)",
            run=_create_user,
            configure=_configure_create_user,
        )
    ],
    description="Accounts, login sessions, person access grants, API tokens",
)
