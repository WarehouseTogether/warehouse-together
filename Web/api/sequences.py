from flask.views import MethodView
from flask_smorest import Blueprint, abort
from flask_security import roles_required
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
import re

from Web.database import db
from Web.error_text import public_error_text
from Web.models import SequenceRegistry
from .auth_utils import require_session_or_api_key
from Web.api.schemas import (
    SequenceSchema,
    SequencePaginationParameters,
    SequenceStateSchema,
    SequenceNextRequestSchema,
    SequenceNextResponseSchema,
    SequenceSetValueSchema,
    SequenceRestartSchema,
    SequenceUpdateSchema,
    wrap_schema_data,
    wrap_schema_list
)

blp = Blueprint(
    'sequences', 'sequences', url_prefix='/api/sequences',
    description='Operations on sequences for ID generation (LPNs, packages, shipments)'
)

# Envelopes for Swagger and AI documentation
SequenceEnvelope = wrap_schema_data(SequenceSchema)
SequenceListEnvelope = wrap_schema_list(SequenceSchema)
SequenceStateEnvelope = wrap_schema_data(SequenceStateSchema)
SequenceNextResponseEnvelope = wrap_schema_data(SequenceNextResponseSchema)

def wrap_data(data):
    return {"data": data}

def wrap_list(data, meta):
    return {"data": data, "meta": meta}


def sanitize_sequence_name(code: str) -> str:
    """
    Derive a safe Postgres sequence name from code.
    - lowercase
    - keep [a-z0-9_], replace others with _
    - collapse multiple underscores
    - prefix seq_
    """
    # lowercase and replace non-alphanumeric with underscore
    safe = re.sub(r'[^a-z0-9_]', '_', code.lower())
    # collapse multiple underscores
    safe = re.sub(r'_+', '_', safe)
    # strip leading/trailing underscores
    safe = safe.strip('_')
    return f"seq_{safe}"


def validate_sequence_params(data: dict) -> list:
    """
    Validate sequence parameters beyond schema validation.
    Returns list of error strings.
    """
    errors = []

    if data.get('increment_by') == 0:
        errors.append("increment_by cannot be zero")

    min_val = data.get('min_value')
    max_val = data.get('max_value')
    start_val = data.get('start_value')

    if min_val is not None and max_val is not None:
        if min_val > max_val:
            errors.append("min_value must be <= max_value")

    if min_val is not None and start_val is not None:
        if start_val < min_val:
            errors.append("start_value must be >= min_value")

    if max_val is not None and start_val is not None:
        if start_val > max_val:
            errors.append("start_value must be <= max_value")

    return errors


def format_sequence_value(value: int, prefix: str, suffix: str, pad_width: int, pad_char: str) -> str:
    """Format a sequence value with prefix, padding, and suffix"""
    if pad_width > 0:
        numeric_str = str(value).rjust(pad_width, pad_char)
    else:
        numeric_str = str(value)
    return f"{prefix}{numeric_str}{suffix}"


@blp.route('')
class SequencesView(MethodView):

    @require_session_or_api_key
    @blp.arguments(SequencePaginationParameters, location='query')
    @blp.response(200, SequenceListEnvelope)
    def get(self, args):
        """List sequences with filtering, sorting and pagination"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        active_filter = args.get('active')
        search_query = args.get('q')
        sort = args.get('sort', 'code')

        query = SequenceRegistry.query

        # Filtering
        if active_filter is not None:
            query = query.filter(SequenceRegistry.is_active == active_filter)

        if search_query:
            search_pattern = f"%{search_query}%"
            query = query.filter(
                db.or_(
                    SequenceRegistry.code.ilike(search_pattern),
                    SequenceRegistry.description.ilike(search_pattern)
                )
            )

        # Sorting
        if sort:
            sort_desc = sort.startswith('-')
            sort_field = sort.lstrip('-')

            if hasattr(SequenceRegistry, sort_field):
                order_col = getattr(SequenceRegistry, sort_field)
                query = query.order_by(order_col.desc() if sort_desc else order_col)
            else:
                query = query.order_by(SequenceRegistry.code)
        else:
            query = query.order_by(SequenceRegistry.code)

        # Pagination
        total = query.count()
        sequences = query.offset((page_number - 1) * page_size).limit(page_size).all()

        meta = {
            "page_number": page_number,
            "page_size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size
        }

        return wrap_list([seq.to_dict() for seq in sequences], meta)

    @require_session_or_api_key
    @roles_required('admin')
    @blp.arguments(SequenceSchema)
    @blp.response(201, SequenceEnvelope)
    def post(self, seq_data):
        """Create a new sequence (registry + DB sequence)"""
        # Validate parameters
        validation_errors = validate_sequence_params(seq_data)
        if validation_errors:
            abort(422, message="; ".join(validation_errors))

        code = seq_data['code']
        db_schema = seq_data.get('db_schema', 'engine')

        # Check if code already exists
        existing = SequenceRegistry.query.filter_by(code=code).first()
        if existing:
            abort(409, message=f"Sequence with code '{code}' already exists")

        # Derive sequence name
        db_sequence_name = sanitize_sequence_name(code)

        # Check if DB sequence already exists
        existing_seq = SequenceRegistry.query.filter_by(
            db_schema=db_schema,
            db_sequence_name=db_sequence_name
        ).first()
        if existing_seq:
            abort(409, message=f"Database sequence '{db_schema}.{db_sequence_name}' already exists")

        # Build CREATE SEQUENCE SQL (safe - no user input in identifiers)
        start_value = seq_data['start_value']
        increment_by = seq_data.get('increment_by', 1)
        min_value = seq_data.get('min_value')
        max_value = seq_data.get('max_value')
        cycle = seq_data.get('cycle', False)

        sql_parts = [f'CREATE SEQUENCE "{db_schema}"."{db_sequence_name}"']
        sql_parts.append(f'INCREMENT BY {increment_by}')
        sql_parts.append(f'START WITH {start_value}')

        if min_value is not None:
            sql_parts.append(f'MINVALUE {min_value}')
        else:
            sql_parts.append('NO MINVALUE')

        if max_value is not None:
            sql_parts.append(f'MAXVALUE {max_value}')
        else:
            sql_parts.append('NO MAXVALUE')

        sql_parts.append('CYCLE' if cycle else 'NO CYCLE')

        create_sql = ' '.join(sql_parts)

        try:
            # Create the database sequence
            db.session.execute(text(create_sql))

            # Create registry entry
            new_seq = SequenceRegistry(
                code=code,
                db_schema=db_schema,
                db_sequence_name=db_sequence_name,
                description=seq_data.get('description'),
                is_active=seq_data.get('is_active', True),
                start_value=start_value,
                increment_by=increment_by,
                min_value=min_value,
                max_value=max_value,
                cycle=cycle,
                prefix=seq_data.get('prefix', ''),
                suffix=seq_data.get('suffix', ''),
                pad_width=seq_data.get('pad_width', 0),
                pad_char=seq_data.get('pad_char', '0')
            )

            db.session.add(new_seq)
            db.session.commit()

            return wrap_data(new_seq.to_dict()), 201

        except IntegrityError as e:
            db.session.rollback()
            abort(409, message=f"Database error: {public_error_text(e)}")
        except Exception as e:
            db.session.rollback()
            abort(500, message=f"Failed to create sequence: {public_error_text(e)}")


@blp.route('/<string:code>')
class SequenceView(MethodView):

    @require_session_or_api_key
    @blp.response(200, SequenceEnvelope)
    def get(self, code):
        """Get sequence configuration"""
        seq = SequenceRegistry.query.filter_by(code=code).first()
        if not seq:
            abort(404, message=f"Sequence '{code}' not found")

        return wrap_data(seq.to_dict())

    @require_session_or_api_key
    @roles_required('admin')
    @blp.arguments(SequenceUpdateSchema)
    @blp.response(200, SequenceEnvelope)
    def patch(self, update_data, code):
        """Update sequence configuration (ALTER + registry)"""
        seq = SequenceRegistry.query.filter_by(code=code).first()
        if not seq:
            abort(404, message=f"Sequence '{code}' not found")

        # Build ALTER SEQUENCE SQL for allowed parameters
        alter_parts = []

        if 'increment_by' in update_data:
            if update_data['increment_by'] == 0:
                abort(422, message="increment_by cannot be zero")
            alter_parts.append(f"INCREMENT BY {update_data['increment_by']}")
            seq.increment_by = update_data['increment_by']

        if 'min_value' in update_data:
            if update_data['min_value'] is not None:
                alter_parts.append(f"MINVALUE {update_data['min_value']}")
            else:
                alter_parts.append("NO MINVALUE")
            seq.min_value = update_data['min_value']

        if 'max_value' in update_data:
            if update_data['max_value'] is not None:
                alter_parts.append(f"MAXVALUE {update_data['max_value']}")
            else:
                alter_parts.append("NO MAXVALUE")
            seq.max_value = update_data['max_value']

        if 'cycle' in update_data:
            alter_parts.append("CYCLE" if update_data['cycle'] else "NO CYCLE")
            seq.cycle = update_data['cycle']

        # Validate min/max relationship
        if seq.min_value is not None and seq.max_value is not None:
            if seq.min_value > seq.max_value:
                abort(422, message="min_value must be <= max_value")

        # Execute ALTER SEQUENCE if needed
        if alter_parts:
            alter_sql = f'ALTER SEQUENCE "{seq.db_schema}"."{seq.db_sequence_name}" ' + ' '.join(alter_parts)
            try:
                db.session.execute(text(alter_sql))
            except Exception as e:
                db.session.rollback()
                abort(500, message=f"Failed to alter sequence: {public_error_text(e)}")

        # Update registry fields (non-sequence parameters)
        if 'description' in update_data:
            seq.description = update_data['description']
        if 'is_active' in update_data:
            seq.is_active = update_data['is_active']
        if 'prefix' in update_data:
            seq.prefix = update_data['prefix']
        if 'suffix' in update_data:
            seq.suffix = update_data['suffix']
        if 'pad_width' in update_data:
            seq.pad_width = update_data['pad_width']
        if 'pad_char' in update_data:
            seq.pad_char = update_data['pad_char']

        try:
            db.session.commit()
            return wrap_data(seq.to_dict())
        except Exception as e:
            db.session.rollback()
            abort(500, message=f"Failed to update sequence: {public_error_text(e)}")

    @require_session_or_api_key
    @roles_required('admin')
    @blp.response(204)
    def delete(self, code):
        """Deactivate sequence (soft delete)"""
        seq = SequenceRegistry.query.filter_by(code=code).first()
        if not seq:
            abort(404, message=f"Sequence '{code}' not found")

        seq.is_active = False

        try:
            db.session.commit()
            return '', 204
        except Exception as e:
            db.session.rollback()
            abort(500, message=f"Failed to deactivate sequence: {public_error_text(e)}")


@blp.route('/<string:code>/state')
class SequenceStateView(MethodView):

    @require_session_or_api_key
    @blp.response(200, SequenceStateEnvelope)
    def get(self, code):
        """Get sequence runtime state (does NOT increment)"""
        seq = SequenceRegistry.query.filter_by(code=code).first()
        if not seq:
            abort(404, message=f"Sequence '{code}' not found")

        # Query sequence state (safe - identifiers from registry only)
        state_sql = f'SELECT last_value, is_called FROM "{seq.db_schema}"."{seq.db_sequence_name}"'

        try:
            result = db.session.execute(text(state_sql)).fetchone()
            last_value = result[0] if result else None
            is_called = result[1] if result else False
        except Exception as e:
            abort(500, message=f"Failed to query sequence state: {public_error_text(e)}")

        state_data = seq.to_dict()
        state_data['last_value'] = last_value
        state_data['is_called'] = is_called

        return wrap_data(state_data)


@blp.route('/<string:code>/next')
class SequenceNextView(MethodView):

    @require_session_or_api_key
    @blp.arguments(SequenceNextRequestSchema)
    @blp.response(200, SequenceNextResponseEnvelope)
    def post(self, next_data, code):
        """Get next value(s) from sequence (increments sequence)"""
        seq = SequenceRegistry.query.filter_by(code=code).first()
        if not seq:
            abort(404, message=f"Sequence '{code}' not found")

        if not seq.is_active:
            abort(409, message=f"Sequence '{code}' is inactive")

        count = next_data.get('count', 1)
        do_format = next_data.get('format', False)

        # Get next values (safe - identifier from registry only)
        # Use generate_series to get multiple values in one query
        next_sql = f'''
            SELECT nextval('"{seq.db_schema}"."{seq.db_sequence_name}"') AS v
            FROM generate_series(1, :count)
        '''

        try:
            result = db.session.execute(text(next_sql), {'count': count})
            values = [row[0] for row in result]
        except Exception as e:
            abort(500, message=f"Failed to get next values: {public_error_text(e)}")

        formatted = None
        if do_format:
            formatted = [
                format_sequence_value(v, seq.prefix, seq.suffix, seq.pad_width, seq.pad_char)
                for v in values
            ]

        response_data = {
            'code': code,
            'count': count,
            'values': values,
            'formatted': formatted
        }

        return wrap_data(response_data)


@blp.route('/<string:code>/set')
class SequenceSetView(MethodView):

    @require_session_or_api_key
    @roles_required('admin')
    @blp.arguments(SequenceSetValueSchema)
    @blp.response(200)
    def post(self, set_data, code):
        """Set current value of sequence"""
        seq = SequenceRegistry.query.filter_by(code=code).first()
        if not seq:
            abort(404, message=f"Sequence '{code}' not found")

        value = set_data['value']
        is_called = set_data.get('is_called', True)

        # Use setval (safe - identifier from registry only)
        setval_sql = f"SELECT setval('\"{seq.db_schema}\".\"{seq.db_sequence_name}\"', :value, :is_called)"

        try:
            db.session.execute(text(setval_sql), {'value': value, 'is_called': is_called})
            db.session.commit()
            return wrap_data({'message': f"Sequence '{code}' set to {value}"})
        except Exception as e:
            db.session.rollback()
            abort(500, message=f"Failed to set sequence value: {public_error_text(e)}")


@blp.route('/<string:code>/restart')
class SequenceRestartView(MethodView):

    @require_session_or_api_key
    @roles_required('admin')
    @blp.arguments(SequenceRestartSchema)
    @blp.response(200)
    def post(self, restart_data, code):
        """Restart sequence at specified value"""
        seq = SequenceRegistry.query.filter_by(code=code).first()
        if not seq:
            abort(404, message=f"Sequence '{code}' not found")

        start_value = restart_data['start_value']

        # Use ALTER SEQUENCE RESTART (safe - identifier from registry only)
        restart_sql = f'ALTER SEQUENCE "{seq.db_schema}"."{seq.db_sequence_name}" RESTART WITH {start_value}'

        try:
            db.session.execute(text(restart_sql))
            db.session.commit()
            return wrap_data({'message': f"Sequence '{code}' restarted at {start_value}"})
        except Exception as e:
            db.session.rollback()
            abort(500, message=f"Failed to restart sequence: {public_error_text(e)}")
