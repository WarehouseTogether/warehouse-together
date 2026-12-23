"""Page operations for Import & Export. The pages that call them decide who may.

Files travel inside the ordinary action request and response, as base64.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any, Dict, Mapping, Optional, Tuple


def _user() -> Optional[str]:
    from flask_security import current_user

    return getattr(current_user, "email", None) if getattr(current_user, "is_authenticated", False) else None


def _uploaded(value: Any) -> Tuple[str, bytes]:
    from Web.data_exchange.files import MAX_BYTES

    if not isinstance(value, Mapping) or not value.get("content"):
        raise ValueError("Choose a file")
    encoded = str(value["content"])
    if len(encoded) > MAX_BYTES * 4 // 3 + 4:
        raise ValueError(f"The file is larger than {MAX_BYTES // 1024 // 1024} MB")
    try:
        return str(value.get("name") or "file"), base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("The file did not arrive in one piece. Try again") from None


def _download(name: str, content: bytes) -> Dict[str, Any]:
    from Web.data_exchange.files import CONTENT_TYPES

    return {"download": {"name": name, "type": CONTENT_TYPES[name.rsplit(".", 1)[1]],
                         "content": base64.b64encode(content).decode()}}


def _saving(function, *args, **kwargs):
    from Web.database import db

    try:
        result = function(*args, **kwargs)
        db.session.commit()
        return result
    except Exception:
        db.session.rollback()
        raise


def _records(count: int) -> str:
    return f"{count:,} record{'' if count == 1 else 's'}"


def check_file(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.imports import check_file as check

    name, content = _uploaded(params.get("file"))
    run = check(params.get("layout_id"), name, content, user=_user())
    message = f"{_records(run.ready_count)} ready to load"
    if run.problem_count:
        message += f", {run.problem_count:,} with problems"
    return {"run_id": run.id, "message": message}


def load(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.imports import load_run

    run = load_run(params.get("run_id"), user=_user())
    message = f"{_records(run.loaded_count)} loaded"
    if run.problem_count:
        message += f", {run.problem_count:,} not loaded"
    return {"run_id": run.id, "message": message}


def discard(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.imports import discard_run

    return {"run_id": discard_run(params.get("run_id")).id}


def problem_file(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.imports import problem_file as build

    return _download(*build(params.get("run_id")))


def template(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.layouts import get_layout, template as build

    return _download(*build(get_layout(params.get("layout_id"), direction="IMPORT")))


def _layout_result(layout) -> Dict[str, Any]:
    return {"layout_id": layout.id, "name": layout.name, "direction": layout.direction}


def create_layout(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.layouts import create_layout as create

    sample = _uploaded(params["sample"])[1] if params.get("sample") else None
    return _layout_result(_saving(create, params, sample=sample, user=_user()))


def update_layout(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.layouts import get_layout, update_layout as update

    layout = get_layout(params.get("layout_id"), editable=True)
    _saving(update, layout, params)
    return _layout_result(layout)


def copy_layout(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.layouts import copy_layout as copy, get_layout

    return _layout_result(_saving(copy, get_layout(params.get("layout_id")), params.get("name"), user=_user()))


def delete_layout(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.layouts import get_layout
    from Web.database import db

    layout = get_layout(params.get("layout_id"), editable=True)
    result = _layout_result(layout)
    _saving(db.session.delete, layout)
    return result


def layout_columns(params: Mapping[str, Any], _source: str) -> Any:
    from Web.data_exchange.layouts import column_rows, get_layout

    return column_rows(get_layout(params.get("layout_id")))


def update_column(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.layouts import get_column, update_column as update

    values = dict(params)
    if values.get("heading_choice"):
        values["heading"] = values["heading_choice"]
    row = get_column(params.get("column_id"))
    _saving(update, row, values)
    return {"column_id": row.id}


def _move(step: int):
    def move(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
        from Web.data_exchange.layouts import get_column, move_column

        row = get_column(params.get("column_id"))
        _saving(move_column, row, step)
        return {"column_id": row.id}
    return move


def add_text_column(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.layouts import add_text_column as add, get_layout

    row = _saving(add, get_layout(params.get("layout_id"), editable=True), params.get("heading"), params.get("value"))
    return {"column_id": row.id}


def delete_text_column(params: Mapping[str, Any], _source: str) -> Dict[str, Any]:
    from Web.data_exchange.layouts import get_column
    from Web.database import db

    row = get_column(params.get("column_id"))
    if row.field is not None:
        raise ValueError("Only fixed text columns can be removed. Untick Use this column instead")
    _saving(db.session.delete, row)
    return {}


OPERATIONS = {
    "data.check_file": check_file,
    "data.load": load,
    "data.discard": discard,
    "data.problem_file": problem_file,
    "data.template": template,
    "data.create_layout": create_layout,
    "data.update_layout": update_layout,
    "data.copy_layout": copy_layout,
    "data.delete_layout": delete_layout,
    "data.layout_columns": layout_columns,
    "data.update_column": update_column,
    "data.move_column_up": _move(-1),
    "data.move_column_down": _move(1),
    "data.add_text_column": add_text_column,
    "data.delete_text_column": delete_text_column,
}
