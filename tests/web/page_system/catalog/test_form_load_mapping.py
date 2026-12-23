"""Form fields must be mapped to the load_sql column that holds their value.

The form loader fills only fields with ``autoPopulateColumn``. A field whose
load_sql column merely shares its name opens blank, and saving the form then
overwrites the record with blanks.
"""

import json
from pathlib import Path

import pytest
import sqlparse
from sqlparse.sql import Identifier, IdentifierList
from sqlparse.tokens import DML, Keyword, Whitespace

ROOT = Path(__file__).resolve().parents[4] / "Web/page_system/catalog"


def _select_columns(sql: str) -> set[str]:
    """Output column names of the outermost SELECT, ``*`` for a wildcard."""
    columns: set[str] = set()
    selecting = False
    for token in sqlparse.parse(sql)[0].tokens:
        if token.ttype is DML and token.normalized == "SELECT":
            selecting = True
        elif selecting and token.ttype is Keyword and token.normalized == "FROM":
            break
        elif selecting and token.ttype is not Whitespace:
            items = token.get_identifiers() if isinstance(token, IdentifierList) else [token]
            for item in items:
                if str(item).strip().endswith("*"):
                    columns.add("*")
                elif isinstance(item, Identifier):
                    columns.add(item.get_alias() or item.get_name())
    return columns


def _unmapped_fields(config: dict) -> list[str]:
    columns = _select_columns(config.get("load_sql") or "")
    return [
        field["name"]
        for field in config.get("form_structure") or []
        if field.get("name") in columns
        and field.get("type") not in ("button", "password")
        and not field.get("autoPopulateColumn")
    ]


def _form_pages():
    manifest = json.loads((ROOT / "manifest.json").read_text())
    for folder in manifest["folders"]:
        for page in folder.get("pages", []):
            if page["type"] == "Form":
                config = json.loads((ROOT / page["config"]).read_text())
                if config.get("load_sql"):
                    yield pytest.param(config, id=page["name"])


@pytest.mark.parametrize("config", _form_pages())
def test_loaded_columns_reach_their_fields(config):
    assert _unmapped_fields(config) == []


@pytest.mark.parametrize("config", _form_pages())
def test_load_sql_fills_at_least_one_field(config):
    """A load query that fills nothing is the same bug under other names."""
    assert any(field.get("autoPopulateColumn") for field in config["form_structure"])


def test_unmapped_field_is_detected():
    config = {
        "load_sql": "WITH x AS (SELECT 1 AS other) SELECT c.id, COALESCE(c.name, '') AS txt_name FROM clients c",
        "form_structure": [
            {"name": "id", "type": "text", "autoPopulateColumn": "id"},
            {"name": "txt_name", "type": "text"},
            {"name": "other", "type": "text"},
        ],
    }
    assert _unmapped_fields(config) == ["txt_name"]
