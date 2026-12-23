"""
Table renderer for configurable-page DataTables JSON requests.

Provides server-side pagination, filtering, and sorting for table pages.
"""

from flask import current_app
from Web.database import db
from datetime import datetime
from decimal import Decimal
import json
from sqlalchemy.sql import text
from Web.page_system.table_filters import column_filter_conditions


class OperationSourceError(ValueError):
    """An operation row source refused the request (its ValueError message is for the user)."""


class TableRenderer:
    def __init__(self, yaml_content, page_object, pageversion):
        self.yaml_content = yaml_content
        self.table_json = yaml_content['elements']['table']
        self.parameters = yaml_content.get('parameters', {})
        self.name = yaml_content.get('name', 'table')
        self.sql = yaml_content.get('sql')
        self.columns = yaml_content['elements']['table']['columns']
        self.buttons = yaml_content['elements']['table'].get('buttons', {})
        self.page_object = page_object
        self.pageversion = pageversion

    def custom_serializer(self, obj):
        if isinstance(obj, datetime):
            return obj.strftime("%Y-%m-%d %H:%M:%S")
        try:
            import datetime as _dt
            if isinstance(obj, _dt.date) and not isinstance(obj, _dt.datetime):
                return obj.isoformat()
        except Exception:
            pass
        if isinstance(obj, Decimal):
            # Format Decimal without scientific notation, remove trailing zeros
            if obj == obj.to_integral_value():
                return str(int(obj))
            return format(obj.normalize(), "f").rstrip("0").rstrip(".")
        raise TypeError(f"Type {type(obj)} not serializable")

    def extract_parameters(self, request):
        """Extracts and casts parameters using the shared utility."""
        from Web.page_system.rendering.helpers.page_runtime import (
            extract_page_parameters,
        )

        extras = {}
        if 'filters' in request.args:
            extras['filters'] = request.args.get('filters', '')

        return extract_page_parameters(
            request_args=request.args,
            config={"parameters": self.parameters},
            logger=current_app.logger,
            extra=extras,
        )

    def apply_filters(self, sql, filters, timezone="UTC", now=None):
        """Return (filtered_sql, bind_params) applying provided filters safely."""
        if isinstance(filters, str):
            try:
                filters = json.loads(filters)
            except json.JSONDecodeError:
                raise ValueError("Filters must be a valid JSON string or a dictionary.")

        if not isinstance(filters, dict):
            raise ValueError("Filters must be a dictionary after parsing JSON.")

        where_clauses = []
        bind_params = {}

        text_operator_map = {
            "is-like": "ILIKE",
            "is-not-like": "NOT ILIKE",
            "is-exactly": "=",
            "not-equal-to": "!=",
        }

        numeric_operator_map = {
            "more-than": ">",
            "less-than": "<",
            "equal-to": "=",
            "not-equal-to": "!=",
        }

        from datetime import datetime as _dt, timedelta as _td
        from Web.page_system.table_filters import (
            local_naive_now,
            parse_iso_datetime as _parse_iso_maybe_datetime,
            relative_date_range,
            relative_time_range,
        )

        allowed_columns = {str(key) for key in (self.columns or {}).keys()}

        def _quote_identifier(identifier):
            return '"' + str(identifier).replace('"', '""') + '"'

        local_now = local_naive_now(timezone, now)

        def _resolve_relative_date_range(spec):
            return relative_date_range(spec, local_now.date())

        def _resolve_relative_time_range(spec):
            return relative_time_range(spec, local_now)

        idx = 0
        def compile_condition(column, condition):
            nonlocal idx
            clauses = []
            quoted_column = _quote_identifier(column)

            filter_type = condition.get("type")
            value = condition.get("value")

            col_cfg = (self.columns or {}).get(column, {})
            col_type = str(col_cfg.get("type", "")).lower()
            is_date_like = any(t in col_type for t in ("date", "time", "timestamp"))
            is_numeric_like = any(t in col_type for t in ("int", "numeric", "decimal", "float", "double", "real", "bigint", "smallint", "money"))

            if filter_type in ("is-blank", "is-not-blank"):
                blank_sql = f"NULLIF(BTRIM(CAST({quoted_column} AS TEXT)), '')"
                if filter_type == "is-blank":
                    clauses.append(f"{blank_sql} IS NULL")
                else:
                    clauses.append(f"{blank_sql} IS NOT NULL")
                return clauses

            if is_date_like:
                if filter_type in ("is-exactly", "on"):
                    filter_type = "on-date"
                elif filter_type in ("not-equal-to", "not-on"):
                    filter_type = "not-on-date"
                elif filter_type == "on-or-after":
                    filter_type = "on-or-after-date"
                elif filter_type == "on-or-before":
                    filter_type = "on-or-before-date"
                elif filter_type == "between":
                    filter_type = "between-dates"

            if is_date_like and filter_type in ("relative-date", "relative-time"):
                if filter_type == "relative-time":
                    start, end = _resolve_relative_time_range(value)
                else:
                    start, end = _resolve_relative_date_range(value)

                p_from = f"_f_{idx}_from"
                p_to = f"_f_{idx}_to"
                clauses.append(f"{quoted_column} >= :{p_from} AND {quoted_column} < :{p_to}")
                bind_params[p_from] = start
                bind_params[p_to] = end
                idx += 1
                return clauses

            if is_date_like and filter_type in ("on-date", "not-on-date", "on-datetime", "not-on-datetime", "on-or-after-date", "on-or-after-time", "on-or-before-date", "on-or-before-time", "between-dates", "between-times"):
                if filter_type in ("between-dates", "between-times"):
                    if not isinstance(value, dict):
                        raise ValueError("'between' requires value object {from, to}")
                    v_from = value.get("from")
                    v_to = value.get("to")
                    if not v_from or not v_to:
                        raise ValueError("'between' requires both 'from' and 'to'")
                    dt_from = _parse_iso_maybe_datetime(str(v_from))
                    dt_to = _parse_iso_maybe_datetime(str(v_to))

                    if filter_type == "between-dates":
                        start = _dt.fromisoformat(dt_from.strftime("%Y-%m-%dT00:00:00"))
                        end = _dt.fromisoformat(dt_to.strftime("%Y-%m-%dT00:00:00")) + _td(days=1)
                        dt_from, dt_to = start, end

                    p_from = f"_f_{idx}_from"
                    p_to = f"_f_{idx}_to"
                    clauses.append(f"{quoted_column} >= :{p_from} AND {quoted_column} < :{p_to}")
                    bind_params[p_from] = dt_from
                    bind_params[p_to] = dt_to
                    idx += 1
                    return clauses

                if not isinstance(value, str) or not value.strip():
                    return clauses
                dt = _parse_iso_maybe_datetime(value.strip())
                if filter_type == "on-date":
                    start = _dt.fromisoformat(dt.strftime("%Y-%m-%dT00:00:00"))
                    end = start + _td(days=1)
                    p_from = f"_f_{idx}_from"
                    p_to = f"_f_{idx}_to"
                    clauses.append(f"{quoted_column} >= :{p_from} AND {quoted_column} < :{p_to}")
                    bind_params[p_from] = start
                    bind_params[p_to] = end
                    idx += 1
                elif filter_type == "not-on-date":
                    start = _dt.fromisoformat(dt.strftime("%Y-%m-%dT00:00:00"))
                    end = start + _td(days=1)
                    p_from = f"_f_{idx}_from"
                    p_to = f"_f_{idx}_to"
                    clauses.append(f"({quoted_column} < :{p_from} OR {quoted_column} >= :{p_to})")
                    bind_params[p_from] = start
                    bind_params[p_to] = end
                    idx += 1
                elif filter_type == "on-datetime":
                    p = f"_f_{idx}_dt"
                    clauses.append(f"{quoted_column} = :{p}")
                    bind_params[p] = dt
                    idx += 1
                elif filter_type == "not-on-datetime":
                    p = f"_f_{idx}_dt"
                    clauses.append(f"{quoted_column} != :{p}")
                    bind_params[p] = dt
                    idx += 1
                elif filter_type == "on-or-after-date":
                    start = _dt.fromisoformat(dt.strftime("%Y-%m-%dT00:00:00"))
                    p = f"_f_{idx}_dt"
                    clauses.append(f"{quoted_column} >= :{p}")
                    bind_params[p] = start
                    idx += 1
                elif filter_type == "on-or-after-time":
                    p = f"_f_{idx}_dt"
                    clauses.append(f"{quoted_column} >= :{p}")
                    bind_params[p] = dt
                    idx += 1
                elif filter_type == "on-or-before-date":
                    start = _dt.fromisoformat(dt.strftime("%Y-%m-%dT00:00:00"))
                    end = start + _td(days=1)
                    p = f"_f_{idx}_end"
                    clauses.append(f"{quoted_column} < :{p}")
                    bind_params[p] = end
                    idx += 1
                elif filter_type == "on-or-before-time":
                    p = f"_f_{idx}_dt"
                    clauses.append(f"{quoted_column} <= :{p}")
                    bind_params[p] = dt
                    idx += 1
                return clauses

            if value is None or (isinstance(value, str) and not value.strip()):
                return clauses

            if is_numeric_like and filter_type in numeric_operator_map:
                operator = numeric_operator_map[filter_type]
                p = f"_f_{idx}_num"
                clauses.append(f"{quoted_column} {operator} :{p}")
                bind_params[p] = value
                idx += 1
                return clauses

            if filter_type in text_operator_map:
                operator = text_operator_map[filter_type]
                if filter_type in ("is-like", "is-not-like"):
                    p = f"_f_{idx}_like"
                    clauses.append(f"CAST({quoted_column} AS TEXT) {operator} :{p}")
                    bind_params[p] = f"%{value}%"
                else:
                    p = f"_f_{idx}_eq"
                    clauses.append(f"CAST({quoted_column} AS TEXT) {operator} :{p}")
                    bind_params[p] = str(value)
                idx += 1
                return clauses

            if filter_type in numeric_operator_map:
                operator = numeric_operator_map[filter_type]
                p = f"_f_{idx}_num"
                clauses.append(f"{quoted_column} {operator} :{p}")
                bind_params[p] = value
                idx += 1
                return clauses

            if filter_type not in text_operator_map and filter_type not in numeric_operator_map:
                raise ValueError(f"Unsupported filter type: {filter_type}")

            return clauses

        for raw_column, raw_filter in filters.items():
            column = str(raw_column)
            if column not in allowed_columns or not isinstance(raw_filter, dict):
                continue
            operator, conditions = column_filter_conditions(raw_filter)
            is_group = "conditions" in raw_filter
            column_clauses = []
            for condition in conditions:
                clauses = compile_condition(column, condition)
                if is_group and not clauses:
                    raise ValueError("Every condition in a column filter must have a value")
                column_clauses.extend(clauses)
            if is_group:
                # Parenthesize each date range as well as the whole column group.
                # Other columns always combine with AND, regardless of this operator.
                where_clauses.append("(" + f" {operator.upper()} ".join(
                    f"({clause})" for clause in column_clauses
                ) + ")")
            else:
                where_clauses.extend(column_clauses)

        if where_clauses:
            sql = f"SELECT * FROM ({sql}) AS base_query WHERE " + " AND ".join(where_clauses)

        return sql, bind_params

    def apply_search(self, sql, term):
        """``search_columns``: one search box matching any of those columns (ILIKE, OR)."""
        from Web.page_system.table_rows import search_columns

        names = search_columns(self.table_json)
        term = (term or '').strip()
        if not names or not term:
            return sql, {}
        escaped = term.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        matches = " OR ".join(
            'CAST("' + name.replace('"', '""') + '" AS TEXT) ILIKE :_search ESCAPE \'\\\''
            for name in names
        )
        return f"SELECT * FROM ({sql}) AS search_query WHERE ({matches})", {"_search": f"%{escaped}%"}

    def handle_operation_json(self, request):
        try:
            return self._handle_operation_json(request)
        except OperationSourceError:
            raise
        except ValueError as exc:
            raise OperationSourceError(str(exc)) from exc

    def _handle_operation_json(self, request):
        """Answer a datatables request from the rows of a page operation.

        ``elements.table.source = {"type": "operation", "operation": "area.action"}``
        names a registered page operation. It is called with the page's URL
        parameters and the rows are filtered, sorted and paged in Python, so
        the response has exactly the shape of the SQL path.
        """
        from Web.page_system.rendering.helpers.page_operations import execute_page_operation
        from Web.page_system.table_rows import operation_rows, page_rows, search_columns, search_rows

        source = self.table_json.get('source') or {}
        parameters = self.extract_parameters(request)
        filters = parameters.pop('filters', '')
        result = execute_page_operation(
            source.get('operation'),
            parameters,
            page_name=getattr(self.page_object, 'name', None) or self.name,
            button_id='source',
        )
        order_direction = request.args.get('order[0][dir]', default='asc', type=str).lower()
        names = list((self.columns or {}).keys())
        order_name = self._sort_column(request)
        rows = search_rows(operation_rows(result), search_columns(self.table_json), request.args.get('search', ''))
        total, rows = page_rows(
            rows,
            self.columns or {},
            filters=filters,
            order_column_index=names.index(order_name) if order_name in names else request.args.get('order[0][column]', type=int),
            order_direction=order_direction if order_direction in ('asc', 'desc') else 'asc',
            start=request.args.get('start', default=0, type=int),
            length=request.args.get('length', default=10, type=int),
            timezone=request.args.get('timezone', default='UTC', type=str),
        )
        return {
            "draw": int(request.args.get('draw', default=0)),
            "recordsTotal": total,
            "recordsFiltered": total,
            "data": json.loads(json.dumps(rows, default=self._operation_value)),
        }

    def _sort_column(self, request):
        """The column to sort by. A column of words such as "Mon 04 Jan" names the one holding its real value in sort_by."""
        name = request.args.get('order[0][name]', type=str)
        return ((self.columns or {}).get(name) or {}).get('sort_by') or name

    def _operation_value(self, value):
        try:
            return self.custom_serializer(value)
        except TypeError:
            return str(value)

    def handle_json(self, request):
        """Handle datatables JSON request with pagination, filtering, sorting."""
        if isinstance(self.table_json.get('source'), dict):
            return self.handle_operation_json(request)
        sql = self.yaml_content['elements']['table']['sql']
        try:
            from Web.page_system.rendering.helpers.param_utils import current_user_binds

            parameters = self.extract_parameters(request)
            filters = parameters.get('filters', '')
            parameters.update(current_user_binds())

            start = request.args.get('start', default=0, type=int)
            length = request.args.get('length', default=10, type=int)
            draw = int(request.args.get('draw', default=0))

            order_column_index = request.args.get('order[0][column]', type=int)
            order_direction = request.args.get('order[0][dir]', default='asc', type=str).lower()
            if order_direction not in ['asc', 'desc']:
                order_direction = 'asc'

            allowed_columns = list(self.columns.keys())
            timezone = request.args.get('timezone', default='UTC', type=str)

            if filters:
                sql, filter_params = self.apply_filters(sql, filters, timezone=timezone)
                if isinstance(filter_params, dict):
                    parameters.update(filter_params)

            sql, search_params = self.apply_search(sql, request.args.get('search', ''))
            parameters.update(search_params)

            # The screen names the column; its position is kept for older callers.
            order_name = self._sort_column(request)
            if order_name in allowed_columns:
                order_column_index = allowed_columns.index(order_name)
            if order_column_index is not None and 0 <= order_column_index < len(allowed_columns):
                order_column_name = allowed_columns[order_column_index]
                order_column_name = '"' + str(order_column_name).replace('"', '""') + '"'
                sql = f"SELECT * FROM ({sql}) AS ordered_query ORDER BY {order_column_name} {order_direction}"

            count_query = f"SELECT COUNT(*) FROM ({sql}) AS count_query"
            total_records = db.session.execute(text(count_query), parameters).scalar()

            sql = f"SELECT * FROM ({sql}) AS paginated_query OFFSET :_start LIMIT :_length"
            parameters['_start'] = start
            parameters['_length'] = length

            result = db.session.execute(text(sql), parameters)
            rows = result.fetchall()

            headers = result.keys()
            results = [dict(zip(headers, row)) for row in rows]

            json_data = json.dumps(results, default=self.custom_serializer)

            final_structure = {
                "draw": draw,
                "recordsTotal": total_records,
                "recordsFiltered": total_records,
                "data": json.loads(json_data)
            }

            return final_structure

        except Exception as e:
            error_message = str(e)
            print("Error in handle_json:", error_message)
            print("Generated SQL:", sql)
            raise Exception(f"{error_message} generated from the following SQL: {sql}")
