"""Demo/ops plugin: ``app seed-demo``, ``app eval`` and ``GET /api/v1/demo/status``.

No tables of its own. The demo marker lives in ``DATA_DIR/demo-marker.json``.
"""

from __future__ import annotations

from app.modules.demo import seed
from app.modules.demo.api import router
from app.modules.demo.evals import cli as eval_cli
from app.plugins import CliCommand, Plugin

plugin = Plugin(
    name="demo",
    router=router,
    cli_commands=[
        CliCommand(
            name="seed-demo",
            help="Demo-Familie mit fiktiven Daten in einen eigenen DATA_DIR schreiben",
            run=seed.run,
            configure=seed.configure,
        ),
        CliCommand(
            name="eval",
            help="Extraktions-Benchmark (Demo-Satz oder PRIVATE_EVAL_DIR)",
            run=eval_cli.run,
            configure=eval_cli.configure,
        ),
    ],
    description="Demo mode (seed-demo), extraction benchmark (eval), demo status",
)
