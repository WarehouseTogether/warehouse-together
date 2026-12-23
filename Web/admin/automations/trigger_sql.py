import re
from typing import Iterable, List, Optional

ALLOWED_EVENTS = {"INSERT", "UPDATE", "DELETE"}
ALLOWED_TIMING = {"BEFORE", "AFTER"}


def _validate_identifier(value: str, *, allow_schema: bool = False) -> str:
    if not value or not value.strip():
        raise ValueError("Identifier is required.")
    text = value.strip()
    if allow_schema:
        pattern = r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$"
    else:
        pattern = r"^[A-Za-z_][A-Za-z0-9_]*$"
    if not re.match(pattern, text):
        raise ValueError(f"Invalid identifier '{value}'.")
    return text


def _parse_events(events_text: str) -> List[str]:
    if not events_text:
        raise ValueError("Events are required.")
    raw = [e.strip().upper() for e in re.split(r"[,\s]+", events_text) if e.strip()]
    if not raw:
        raise ValueError("Events are required.")
    invalid = [e for e in raw if e not in ALLOWED_EVENTS]
    if invalid:
        raise ValueError(f"Invalid event(s): {', '.join(invalid)}")
    return list(dict.fromkeys(raw))


def _validate_timing(timing: str) -> str:
    if not timing:
        raise ValueError("Timing is required.")
    normalized = timing.strip().upper()
    if normalized not in ALLOWED_TIMING:
        raise ValueError("Timing must be BEFORE or AFTER.")
    return normalized


def _validate_params(params: Optional[str]) -> str:
    if not params:
        return ""
    text = params.strip()
    if ";" in text:
        raise ValueError("Parameters cannot contain semicolons.")
    if "--" in text or "/*" in text or "*/" in text:
        raise ValueError("Parameters cannot contain SQL comments.")
    return text


def build_trigger_sql(
    *,
    trigger_name: str,
    table_name: str,
    timing: str,
    events: str,
    function_names: Iterable[str],
    function_parameters: Optional[str],
) -> List[str]:
    trigger_name_norm = _validate_identifier(trigger_name)
    table_name_norm = _validate_identifier(table_name, allow_schema=True)
    timing_norm = _validate_timing(timing)
    events_norm = _parse_events(events)
    params_norm = _validate_params(function_parameters)

    function_names_norm = []
    for fn in function_names:
        function_names_norm.append(_validate_identifier(fn))

    trigger_fn_name = f"{trigger_name_norm}_fn"
    perform_lines = []
    for fn in function_names_norm:
        if params_norm:
            perform_lines.append(f"    PERFORM {fn}({params_norm});")
        else:
            perform_lines.append(f"    PERFORM {fn}();")

    if not perform_lines:
        perform_lines.append("    -- No active functions configured.")

    event_list = " OR ".join(events_norm)

    function_sql = "\n".join(
        [
            f"CREATE OR REPLACE FUNCTION {trigger_fn_name}() RETURNS trigger AS $$",
            "BEGIN",
            *perform_lines,
            "    IF TG_OP = 'DELETE' THEN",
            "        RETURN OLD;",
            "    END IF;",
            "    RETURN NEW;",
            "END;",
            "$$ LANGUAGE plpgsql;",
        ]
    )

    drop_trigger_sql = f"DROP TRIGGER IF EXISTS {trigger_name_norm} ON {table_name_norm};"
    create_trigger_sql = (
        f"CREATE TRIGGER {trigger_name_norm} {timing_norm} {event_list} "
        f"ON {table_name_norm} FOR EACH ROW EXECUTE FUNCTION {trigger_fn_name}();"
    )

    return [function_sql, drop_trigger_sql, create_trigger_sql]


def build_disable_sql(*, trigger_name: str, table_name: str) -> str:
    trigger_name_norm = _validate_identifier(trigger_name)
    table_name_norm = _validate_identifier(table_name, allow_schema=True)
    return f"DROP TRIGGER IF EXISTS {trigger_name_norm} ON {table_name_norm};"
