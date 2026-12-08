"""``app eval``: extraction benchmark on the demo set or on ``PRIVATE_EVAL_DIR``.

The run never touches the configured DATA_DIR: ``--provider inprocess`` (default) starts the app on a
temporary DATA_DIR, ``--provider http`` talks to a running server, ``--provider replay`` re-scores saved
predictions. Results (``report.json``, ``predictions/``) are written outside the repository. The terminal
shows numbers only; values appear only with ``--show-values`` and only for the demo set.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import ConfigError, ensure_outside_repo
from app.modules.demo.evals.extractors import ApiExtractor, Extractor, ReplayExtractor, http_client, inprocess_client
from app.modules.demo.evals.golden import GoldenError, load_cases
from app.modules.demo.evals.mapping import load_mapping
from app.modules.demo.evals.report import render_table, to_json
from app.modules.demo.evals.runner import EvalRun, run_cases
from app.modules.demo.paths import demo_dir, evals_dir
from app.plugins import CliContext

PRIVATE_ENV = ("PRIVATE_EVAL_DIR", "GA_PRIVATE_EVAL_DIR")


def configure(parser: Any) -> None:
    parser.add_argument("--set", choices=("demo", "private"), default="demo", help="Demo-Satz oder privater Satz")
    parser.add_argument("--dir", type=Path, default=None, help="Satz-Ordner (Standard: demo/ bzw. PRIVATE_EVAL_DIR)")
    parser.add_argument("--provider", choices=("inprocess", "http", "replay"), default="inprocess")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="Server für --provider http")
    parser.add_argument("--username", default="admin", help="Konto für --provider http")
    parser.add_argument("--password-stdin", action="store_true", help="Passwort von stdin (sonst GA_EVAL_PASSWORD)")
    parser.add_argument("--person-id", default=None, help="Person, bei der --provider http die Dokumente ablegt")
    parser.add_argument(
        "--settings-json", type=Path, default=None, help="Einstellungen (z. B. KI-Anbieter) für inprocess"
    )
    parser.add_argument(
        "--replay", type=Path, default=None, help="Ergebnisordner eines früheren Laufs (--provider replay)"
    )
    parser.add_argument(
        "--ai-url", default=None, help="inprocess: KI-Anbieter (OpenAI-kompatibel), z. B. http://127.0.0.1:1234/v1"
    )
    parser.add_argument("--ai-model", default=None, help="Modell-ID für --ai-url (Standard: erstes Modell des Servers)")
    parser.add_argument("--ai-vision", action="store_true", help="das Modell von --ai-url kann Bilder lesen")
    parser.add_argument("--only", default=None, help="nur Dateien, die auf dieses Muster passen (z. B. 'labor-*')")
    parser.add_argument("--kind", default=None, help="nur diese Dokumentart (z. B. lab_report)")
    parser.add_argument("--out", type=Path, default=None, help="Ergebnisordner (außerhalb des Repos)")
    parser.add_argument("--no-values", action="store_true", help="report.json ohne erkannte/erwartete Werte")
    parser.add_argument("--show-values", action="store_true", help="Abweichungen mit Werten zeigen (nur Demo-Satz)")
    parser.add_argument("--timeout", type=float, default=600.0, help="Sekunden je Dokument")
    parser.add_argument("--fail-under", type=float, default=None, help="Exit 1, wenn F1 gesamt darunter liegt (0..1)")


def set_directory(args: Any) -> Path:
    if args.dir is not None:
        directory = args.dir.expanduser().resolve()
    elif args.set == "demo":
        directory = demo_dir()
    else:
        value = next((os.environ[name] for name in PRIVATE_ENV if os.environ.get(name)), None)
        if not value:
            raise GoldenError("PRIVATE_EVAL_DIR ist nicht gesetzt.")
        directory = Path(value).expanduser().resolve()
    if args.set == "private":
        ensure_outside_repo(directory)  # private documents never live in the repo
    return directory


def output_directory(args: Any, directory: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    if args.out is not None:
        out = args.out.expanduser().resolve()
    elif args.set == "private":
        out = directory / "_results" / stamp
    else:
        out = Path(tempfile.gettempdir()) / "gesundheitsakte-evals" / stamp
    return ensure_outside_repo(out)


def _password(args: Any) -> str:
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    password = os.environ.get("GA_EVAL_PASSWORD")
    if not password:
        raise RuntimeError("Passwort fehlt: --password-stdin oder GA_EVAL_PASSWORD setzen.")
    return password


def _ai_provider(args: Any) -> dict[str, Any] | None:
    """``--ai-url`` (+ ``--ai-model``, ``--ai-vision``) -> body for ``POST /api/v1/ai/providers``."""
    if not getattr(args, "ai_url", None):
        return None
    model = args.ai_model
    if not model:
        import httpx

        try:
            listed = httpx.get(args.ai_url.rstrip("/") + "/models", timeout=10, trust_env=False).json()
            model = listed["data"][0]["id"]
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("--ai-model fehlt und der Server nennt kein Modell.") from exc
    return {
        "name": "Eval",
        "kind": "openai_compatible",
        "baseUrl": args.ai_url,
        "model": model,
        "supportsVision": bool(args.ai_vision),
    }


def write_results(run: EvalRun, out: Path, *, include_values: bool) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    report_path = out / "report.json"
    report_path.write_text(
        json.dumps(to_json(run, include_values=include_values), ensure_ascii=False, indent=2) + "\n", "utf-8"
    )
    if include_values:
        for result in run.results:
            folder = out / "predictions" / result.case.case_id
            folder.mkdir(parents=True, exist_ok=True)
            for target in result.targets:
                text = json.dumps(target.prediction.as_dict(), ensure_ascii=False, indent=2) + "\n"
                (folder / f"{target.target.id}.json").write_text(text, "utf-8")
    return report_path


def run(args: Any, ctx: CliContext) -> int:
    try:
        directory = set_directory(args)
        case_set = load_cases(directory, only=args.only, kind=args.kind)
        out = output_directory(args, directory)
    except (GoldenError, ConfigError, OSError, ValueError) as exc:
        print(f"Abbruch: {exc}", file=sys.stderr)
        return 2
    if not case_set.cases:
        print("Keine passenden Fälle gefunden.", file=sys.stderr)
        return 2
    mapping = load_mapping(evals_dir() / "mapping.yaml")
    show_values = args.show_values and args.set == "demo"
    if args.show_values and not show_values:
        print("Hinweis: --show-values gilt nur für den Demo-Satz.", file=sys.stderr)

    def progress(message: str) -> None:
        print(message, file=sys.stderr)

    try:
        with ExitStack() as stack:
            extractor: Extractor
            if args.provider == "replay":
                if args.replay is None:
                    raise RuntimeError("--replay DIR fehlt.")
                extractor = ReplayExtractor(args.replay.expanduser().resolve())
            elif args.provider == "http":
                if not args.person_id:
                    raise RuntimeError("--person-id fehlt (Person, bei der die Eval-Dokumente abgelegt werden).")
                client = stack.enter_context(http_client(args.url, args.username, _password(args)))
                extractor = ApiExtractor(client, default_person_id=args.person_id, timeout=args.timeout, name="http")
            else:
                settings_json = json.loads(args.settings_json.read_text("utf-8")) if args.settings_json else None
                persons = sorted({c.person for c in case_set.cases if c.person})
                client, person_ids, run_jobs = stack.enter_context(
                    inprocess_client(settings_json, persons, ai_provider=_ai_provider(args))
                )
                first = next(iter(person_ids.values()), None)
                extractor = ApiExtractor(
                    client,
                    person_ids,
                    default_person_id=first,
                    run_jobs=run_jobs,
                    timeout=args.timeout,
                    name="inprocess",
                )
            result = run_cases(case_set.cases, extractor, mapping, set_name=args.set, progress=progress)
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"Abbruch: {exc}", file=sys.stderr)
        return 2
    result.skipped = case_set.skipped
    report_path = write_results(result, out, include_values=not args.no_values)
    print(render_table(result, show_values=show_values))
    print(f"\nBericht: {report_path}")
    if result.not_implemented or not result.scored:
        return 3
    f1 = result.overall.f1
    if args.fail_under is not None and (f1 is None or f1 < args.fail_under):
        return 1
    return 0
