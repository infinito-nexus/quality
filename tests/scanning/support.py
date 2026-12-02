import json
from pathlib import Path

import jsonschema

SCHEMA = Path(__file__).resolve().parent / "sarif-schema-2.1.0.json"


def assert_valid(document: dict) -> None:
    """
    Args:
        document: A SARIF document.

    Raises:
        jsonschema.ValidationError: It breaks the OASIS SARIF 2.1.0 schema.
    """
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft4Validator(schema).validate(document)
