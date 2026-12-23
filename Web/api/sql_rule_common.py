from typing import Optional

from sqlparse import parse
from sqlparse.sql import Parenthesis


_DATA_CHANGING_CTE_KEYWORDS = ("DELETE", "INSERT", "MERGE", "UPDATE")


def _strip_leading_sql_comments(sql_text: str) -> str:
    text = sql_text.lstrip()
    while True:
        if text.startswith("--"):
            line_end = text.find("\n")
            if line_end == -1:
                return ""
            text = text[line_end + 1 :].lstrip()
            continue

        if text.startswith("/*"):
            comment_end = text.find("*/")
            if comment_end == -1:
                return ""
            text = text[comment_end + 2 :].lstrip()
            continue

        return text


def _parenthesis_starts_with_data_changing_statement(token) -> bool:
    if not isinstance(token, Parenthesis):
        return False

    inner_sql = token.value[1:-1]
    leading = _strip_leading_sql_comments(inner_sql)
    if not leading:
        return False

    leading_upper = leading.upper()
    return leading_upper.startswith(_DATA_CHANGING_CTE_KEYWORDS)


def _contains_data_changing_cte(sql_text: str) -> bool:
    for statement in parse(sql_text):
        for token in statement.tokens:
            if _contains_data_changing_parenthesis(token):
                return True
    return False


def _contains_data_changing_parenthesis(token) -> bool:
    if _parenthesis_starts_with_data_changing_statement(token):
        return True

    if not getattr(token, "tokens", None):
        return False

    return any(_contains_data_changing_parenthesis(child) for child in token.tokens)


def normalize_rule_sql(sql_query: Optional[str]) -> str:
    if not isinstance(sql_query, str) or not sql_query.strip():
        raise ValueError("sql_query is required")

    sql_text = sql_query.strip()
    if sql_text.endswith(";"):
        sql_text = sql_text[:-1].strip()

    if not sql_text:
        raise ValueError("sql_query is required")

    if ";" in sql_text:
        raise ValueError("sql_query must contain only a single statement")

    leading = _strip_leading_sql_comments(sql_text)
    if not leading:
        raise ValueError("sql_query must contain a SELECT statement")

    leading_upper = leading.upper()
    if not (leading_upper.startswith("SELECT") or leading_upper.startswith("WITH")):
        raise ValueError("Only SELECT (or WITH...SELECT) queries are allowed")

    if _contains_data_changing_cte(sql_text):
        raise ValueError("WITH queries must not contain INSERT, UPDATE, DELETE or MERGE statements")

    return sql_text


def wrap_rule_sql_for_execution(sql_query: str, limit: int = 1, alias: str = "rule_result") -> str:
    limit_value = int(limit)
    if limit_value < 1:
        raise ValueError("limit must be >= 1")
    safe_alias = "".join(char if char.isalnum() or char == "_" else "_" for char in alias).strip("_") or "rule_result"
    return f"SELECT * FROM ({sql_query}) AS {safe_alias} LIMIT {limit_value}"


def normalize_timeout_ms(value: Optional[int]) -> int:
    timeout = int(value if value is not None else 1500)
    if timeout < 100 or timeout > 10000:
        raise ValueError("timeout_ms must be between 100 and 10000")
    return timeout
