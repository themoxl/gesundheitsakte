"""OpenAPI contract of the integrated app: every component schema name is unique and readable.

FastAPI silently renames two different Pydantic models with the same class name to
``app__modules__<module>__schemas__<Name>``. The generated frontend types (``pnpm gen:api``) then lose the plain
name and ``Schemas['<Name>']`` stops type-checking. Module schemas therefore carry a module prefix when the name
is generic (``VitalsSeriesRead``, ``ImagingSeriesRead`` ...).
"""

from __future__ import annotations

import re
from collections import Counter

from fastapi import FastAPI


def test_openapi_schema_names_are_unique(app: FastAPI) -> None:
    schemas = app.openapi()["components"]["schemas"]
    prefixed = sorted(name for name in schemas if "__" in name)
    assert prefixed == [], f"colliding model names (rename them with a module prefix): {prefixed}"
    # two models that only differ by the Input/Output split share a title; anything else must not
    titles = Counter(
        schema.get("title", name) for name, schema in schemas.items() if not re.search(r"-(Input|Output)$", name)
    )
    duplicates = sorted(title for title, count in titles.items() if count > 1)
    assert duplicates == [], f"duplicate schema titles: {duplicates}"


def test_openapi_operation_ids_are_unique(app: FastAPI) -> None:
    operation_ids = [
        operation["operationId"]
        for path in app.openapi()["paths"].values()
        for operation in path.values()
        if isinstance(operation, dict) and "operationId" in operation
    ]
    duplicates = sorted(op for op, count in Counter(operation_ids).items() if count > 1)
    assert duplicates == []
