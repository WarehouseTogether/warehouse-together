import time
from typing import Optional

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from flask_security import roles_required
from marshmallow import fields, validate
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from werkzeug.exceptions import HTTPException

from Web.api.schemas import PaginationParameters, wrap_schema_data, wrap_schema_list
from Web.database import db
from Web.models import Pages, SearchSources
from .auth_utils import require_session_or_api_key
from .sql_rule_common import normalize_rule_sql, normalize_timeout_ms, wrap_rule_sql_for_execution


search_sources_engine_blp = Blueprint(
    'search_sources_engine',
    'search_sources_engine',
    url_prefix='/api/engine/search-sources',
    description='Global search source management (engine/admin)',
)

global_search_blp = Blueprint(
    'global_search',
    'global_search',
    url_prefix='/api/search',
    description='Runtime global search',
)


class SearchSourcePaginationParameters(PaginationParameters):
    active = fields.Boolean(data_key='filter[active]')
    q = fields.String(data_key='filter[q]')
    sort = fields.String()


class SearchSourceSchema(ma.Schema):
    id = fields.Int(dump_only=True)
    code = fields.String(required=True, validate=validate.Length(min=1, max=200))
    description = fields.String(allow_none=True)
    result_type = fields.String(required=True, validate=validate.Length(min=1, max=100))
    sql_query = fields.String(required=True)
    target_page = fields.String(required=True, validate=validate.Length(min=1, max=255))
    param_mapping = fields.Dict(keys=fields.String(), values=fields.String(), load_default=dict)
    is_active = fields.Boolean(load_default=True)
    min_term_length = fields.Int(load_default=2, validate=validate.Range(min=1, max=100))
    max_results = fields.Int(load_default=1, validate=validate.Range(min=1, max=20))
    timeout_ms = fields.Int(load_default=1500, validate=validate.Range(min=100, max=10000))
    created_at = fields.String(dump_only=True)
    updated_at = fields.String(dump_only=True)


class SearchSourceUpdateSchema(ma.Schema):
    description = fields.String(allow_none=True)
    result_type = fields.String(validate=validate.Length(min=1, max=100))
    sql_query = fields.String()
    target_page = fields.String(validate=validate.Length(min=1, max=255))
    param_mapping = fields.Dict(keys=fields.String(), values=fields.String())
    is_active = fields.Boolean()
    min_term_length = fields.Int(validate=validate.Range(min=1, max=100))
    max_results = fields.Int(validate=validate.Range(min=1, max=20))
    timeout_ms = fields.Int(validate=validate.Range(min=100, max=10000))

    class Meta:
        unknown = ma.EXCLUDE


class SearchSourcePreviewSchema(ma.Schema):
    term = fields.String(required=True)
    limit = fields.Int(load_default=None, allow_none=True, validate=validate.Range(min=1, max=20))


class GlobalSearchParameters(ma.Schema):
    term = fields.String(required=True)


class GlobalSearchResultSchema(ma.Schema):
    source_code = fields.String(required=True)
    result_type = fields.String(required=True)
    title = fields.String(required=True)
    subtitle = fields.String(allow_none=True)
    badge = fields.String(allow_none=True)
    target_page = fields.String(required=True)
    params = fields.Dict(keys=fields.String(), values=fields.Raw(), required=True)


class GlobalSearchResponseSchema(ma.Schema):
    data = fields.List(fields.Nested(GlobalSearchResultSchema), required=True)


class SearchSourcePreviewResponseSchema(ma.Schema):
    code = fields.String(required=True)
    items = fields.List(fields.Nested(GlobalSearchResultSchema), required=True)
    elapsed_ms = fields.Int(required=True)


SearchSourceEnvelope = wrap_schema_data(SearchSourceSchema)
SearchSourceListEnvelope = wrap_schema_list(SearchSourceSchema)
SearchSourcePreviewEnvelope = wrap_schema_data(SearchSourcePreviewResponseSchema)


def wrap_data(data):
    return {'data': data}


def wrap_list(data, meta):
    return {'data': data, 'meta': meta}


def _normalize_code(value):
    code = (value or '').strip()
    if not code:
        raise ValueError('code is required')
    return code


def _normalize_result_type(value):
    result_type = str(value or '').strip()
    if not result_type:
        raise ValueError('result_type is required')
    return result_type


def _normalize_target_page(value):
    target_page = str(value or '').strip()
    if not target_page:
        raise ValueError('target_page is required')
    if not Pages.query.filter_by(name=target_page).first():
        raise ValueError(f"Target page '{target_page}' was not found")
    return target_page


def _normalize_param_mapping(value):
    mapping = value or {}
    if not isinstance(mapping, dict):
        raise ValueError('param_mapping must be an object')
    normalized = {}
    for param_name, column_name in mapping.items():
        clean_param = str(param_name or '').strip()
        clean_column = str(column_name or '').strip()
        if not clean_param or not clean_column:
            continue
        normalized[clean_param] = clean_column
    return normalized


def _validate_source_limits(source: SearchSources) -> None:
    if int(source.min_term_length or 0) < 1:
        raise ValueError('min_term_length must be at least 1')
    if int(source.max_results or 0) < 1 or int(source.max_results or 0) > 20:
        raise ValueError('max_results must be between 1 and 20')
    normalize_timeout_ms(source.timeout_ms)


def build_search_source(code: str, source_data) -> SearchSources:
    """A new, unsaved search source from loaded ``SearchSourceSchema`` data.

    Raises ``ValueError`` for an invalid result type, SQL, target page or
    parameter mapping. Used by the create endpoint and the admin page operation.
    """
    return SearchSources(
        code=code,
        description=source_data.get('description'),
        result_type=_normalize_result_type(source_data.get('result_type')),
        sql_query=normalize_rule_sql(source_data.get('sql_query')),
        target_page=_normalize_target_page(source_data.get('target_page')),
        param_mapping=_normalize_param_mapping(source_data.get('param_mapping')),
        is_active=source_data.get('is_active', True),
        min_term_length=source_data.get('min_term_length', 2),
        max_results=source_data.get('max_results', 1),
        timeout_ms=normalize_timeout_ms(source_data.get('timeout_ms')),
    )


def apply_search_source_changes(source: SearchSources, update_data) -> None:
    """Apply loaded ``SearchSourceUpdateSchema`` data to ``source``.

    Raises ``ValueError`` like ``build_search_source``. Used by the update
    endpoint and the admin page operation.
    """
    if 'description' in update_data:
        source.description = update_data.get('description')
    if 'result_type' in update_data:
        source.result_type = _normalize_result_type(update_data.get('result_type'))
    if 'sql_query' in update_data:
        source.sql_query = normalize_rule_sql(update_data.get('sql_query'))
    if 'target_page' in update_data:
        source.target_page = _normalize_target_page(update_data.get('target_page'))
    if 'param_mapping' in update_data:
        source.param_mapping = _normalize_param_mapping(update_data.get('param_mapping'))
    if 'is_active' in update_data:
        source.is_active = bool(update_data.get('is_active'))
    if 'min_term_length' in update_data:
        source.min_term_length = update_data.get('min_term_length')
    if 'max_results' in update_data:
        source.max_results = update_data.get('max_results')
    if 'timeout_ms' in update_data:
        source.timeout_ms = normalize_timeout_ms(update_data.get('timeout_ms'))


def _search_source_or_404(code: str) -> SearchSources:
    source = SearchSources.query.filter_by(code=code).first()
    if not source:
        abort(404, message=f"Search source '{code}' not found")
    return source


def _active_search_sources():
    return SearchSources.query.filter_by(is_active=True).order_by(SearchSources.code).all()


def _json_safe(value):
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return value


def _first_present(mapping, names):
    for name in names:
        if name in mapping and mapping[name] is not None:
            return mapping[name]
    return None


def _result_from_row(source: SearchSources, row) -> Optional[dict]:
    mapping = dict(row._mapping)
    title_value = _first_present(mapping, ('title', 'label', 'name', 'description'))
    if title_value is None:
        for value in mapping.values():
            if value is not None:
                title_value = value
                break
    if title_value is None:
        return None

    params = {}
    for param_name, column_name in (source.param_mapping or {}).items():
        if column_name not in mapping or mapping[column_name] is None:
            continue
        params[param_name] = _json_safe(mapping[column_name])

    return {
        'source_code': source.code,
        'result_type': source.result_type,
        'title': str(title_value),
        'subtitle': str(mapping['subtitle']) if mapping.get('subtitle') is not None else None,
        'badge': str(mapping['badge']) if mapping.get('badge') is not None else None,
        'target_page': source.target_page,
        'params': params,
    }


def _execute_search_source(source: SearchSources, *, term: str, limit: Optional[int] = None, enforce_min_term: bool = True):
    if not source.is_active:
        abort(409, message=f"Search source '{source.code}' is inactive")

    term = term or ''
    if enforce_min_term and len(term) < int(source.min_term_length or 1):
        return [], 0

    bounded_limit = max(1, min(int(limit or source.max_results or 1), int(source.max_results or 1), 20))
    sql_query = normalize_rule_sql(source.sql_query)
    timeout_ms = normalize_timeout_ms(source.timeout_ms)
    execution_sql = wrap_rule_sql_for_execution(sql_query, bounded_limit, alias='search_result')
    sql_params = {
        'term': term,
        'term_prefix': f'{term}%',
        'term_like': f'%{term}%',
        'limit': bounded_limit,
    }

    start = time.perf_counter()
    try:
        db.session.execute(text(f'SET LOCAL statement_timeout = {timeout_ms}'))
        result = db.session.execute(text(execution_sql), sql_params)
        rows = result.fetchall()
        result.close()
        items = []
        for row in rows:
            item = _result_from_row(source, row)
            if item is not None:
                items.append(item)
        return items, int((time.perf_counter() - start) * 1000)
    except ValueError:
        raise
    except DBAPIError as error:
        raise ValueError(f"Search source execution failed: {str(getattr(error, 'orig', error))}") from error
    finally:
        try:
            db.session.rollback()
        except Exception:
            pass


@search_sources_engine_blp.route('')
class SearchSourceListView(MethodView):

    @require_session_or_api_key
    @roles_required('admin')
    @search_sources_engine_blp.arguments(SearchSourcePaginationParameters, location='query')
    @search_sources_engine_blp.response(200, SearchSourceListEnvelope)
    def get(self, args):
        """List global search sources"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        active_filter = args.get('active')
        search_query = args.get('q')
        sort = args.get('sort', 'code')

        query = SearchSources.query
        if active_filter is not None:
            query = query.filter(SearchSources.is_active == active_filter)
        if search_query:
            search_pattern = f"%{search_query}%"
            query = query.filter(
                db.or_(
                    SearchSources.code.ilike(search_pattern),
                    SearchSources.description.ilike(search_pattern),
                    SearchSources.result_type.ilike(search_pattern),
                    SearchSources.target_page.ilike(search_pattern),
                )
            )

        allowed_sort_fields = {
            'code': SearchSources.code,
            '-code': SearchSources.code.desc(),
            'created_at': SearchSources.created_at,
            '-created_at': SearchSources.created_at.desc(),
            'updated_at': SearchSources.updated_at,
            '-updated_at': SearchSources.updated_at.desc(),
            'is_active': SearchSources.is_active,
            '-is_active': SearchSources.is_active.desc(),
            'result_type': SearchSources.result_type,
            '-result_type': SearchSources.result_type.desc(),
        }
        query = query.order_by(allowed_sort_fields.get(sort, SearchSources.code))

        total = query.count()
        sources = query.offset((page_number - 1) * page_size).limit(page_size).all()
        meta = {
            'page_number': page_number,
            'page_size': page_size,
            'total': total,
            'total_pages': (total + page_size - 1) // page_size,
        }
        return wrap_list([source.to_dict() for source in sources], meta)

    @require_session_or_api_key
    @roles_required('admin')
    @search_sources_engine_blp.arguments(SearchSourceSchema)
    @search_sources_engine_blp.response(201, SearchSourceEnvelope)
    def post(self, source_data):
        """Create a global search source"""
        try:
            code = _normalize_code(source_data.get('code'))
            if SearchSources.query.filter_by(code=code).first():
                abort(409, message=f"Search source '{code}' already exists")

            source = build_search_source(code, source_data)
            _validate_source_limits(source)
            db.session.add(source)
            db.session.commit()
            return wrap_data(source.to_dict()), 201
        except ValueError as error:
            db.session.rollback()
            abort(422, message=str(error))
        except IntegrityError:
            db.session.rollback()
            abort(409, message=f"Search source '{source_data.get('code')}' already exists")
        except HTTPException:
            db.session.rollback()
            raise
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to create search source: {str(error)}")


@search_sources_engine_blp.route('/<string:code>')
class SearchSourceView(MethodView):

    @require_session_or_api_key
    @roles_required('admin')
    @search_sources_engine_blp.response(200, SearchSourceEnvelope)
    def get(self, code):
        """Get global search source by code"""
        source = _search_source_or_404(code)
        return wrap_data(source.to_dict())

    @require_session_or_api_key
    @roles_required('admin')
    @search_sources_engine_blp.arguments(SearchSourceUpdateSchema)
    @search_sources_engine_blp.response(200, SearchSourceEnvelope)
    def patch(self, update_data, code):
        """Update global search source"""
        source = _search_source_or_404(code)

        try:
            apply_search_source_changes(source, update_data)
            _validate_source_limits(source)
            db.session.commit()
            return wrap_data(source.to_dict())
        except ValueError as error:
            db.session.rollback()
            abort(422, message=str(error))
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to update search source: {str(error)}")

    @require_session_or_api_key
    @roles_required('admin')
    @search_sources_engine_blp.response(204)
    def delete(self, code):
        """Deactivate global search source"""
        source = _search_source_or_404(code)
        source.is_active = False
        try:
            db.session.commit()
            return '', 204
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to deactivate search source: {str(error)}")


@search_sources_engine_blp.route('/<string:code>/preview')
class SearchSourcePreviewView(MethodView):

    @require_session_or_api_key
    @roles_required('admin')
    @search_sources_engine_blp.arguments(SearchSourcePreviewSchema)
    @search_sources_engine_blp.response(200, SearchSourcePreviewEnvelope)
    def post(self, request_data, code):
        """Preview global search source results"""
        source = _search_source_or_404(code)
        try:
            items, elapsed_ms = _execute_search_source(
                source,
                term=request_data.get('term') or '',
                limit=request_data.get('limit'),
                enforce_min_term=False,
            )
            return wrap_data({'code': source.code, 'items': items, 'elapsed_ms': elapsed_ms})
        except ValueError as error:
            abort(422, message=str(error))


@global_search_blp.route('')
class GlobalSearchView(MethodView):

    @require_session_or_api_key
    @global_search_blp.arguments(GlobalSearchParameters, location='query')
    @global_search_blp.response(200, GlobalSearchResponseSchema)
    def get(self, args):
        """Search all active global search sources"""
        term = args.get('term') or ''
        if not term:
            return {'data': []}

        sources = _active_search_sources()
        results = []
        for source in sources:
            if len(term) < int(source.min_term_length or 1):
                continue
            try:
                items, _elapsed_ms = _execute_search_source(source, term=term, enforce_min_term=True)
                results.extend(items)
            except ValueError:
                continue
        return {'data': results}
