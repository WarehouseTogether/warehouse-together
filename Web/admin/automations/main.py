from flask import Blueprint, request, jsonify
from sqlalchemy import text
from flask_security import roles_required
from Web.database import db
from Web.models import AutomationTriggers, AutomationFunctions
from .trigger_sql import build_trigger_sql, build_disable_sql

# API Blueprint for React admin UI
automations_bp = Blueprint('automations_bp', __name__, url_prefix='/gui/admin/automations')


def _serialize_trigger(trigger: AutomationTriggers, function_count: int) -> dict:
    return {
        'id': trigger.id,
        'name': trigger.name,
        'trigger_name': trigger.trigger_name,
        'table_name': trigger.table_name or trigger.table,
        'timing': trigger.timing,
        'events': trigger.events,
        'enabled': bool(trigger.enabled),
        'description': trigger.description,
        'display_weight': trigger.display_weight,
        'function_parameters': trigger.trigger_function_parameters,
        'function_count': function_count,
    }


def _serialize_function(fn: AutomationFunctions) -> dict:
    return {
        'id': fn.id,
        'name': fn.name,
        'function_name': fn.function_name,
        'description': fn.description,
        'sql': fn.sql,
        'active': bool(fn.active),
        'library': bool(fn.library),
        'display_sequence': fn.display_sequence,
    }

# ----------------------------
# React Admin JSON Endpoints
# ----------------------------

@automations_bp.route('/triggers', methods=['GET'])
@roles_required('admin')
def api_list_triggers():
    triggers = AutomationTriggers.query.order_by(AutomationTriggers.display_weight).all()
    results = []
    for t in triggers:
        count = AutomationFunctions.query.filter_by(trigger_id=t.id).count()
        results.append(_serialize_trigger(t, count))
    return jsonify({'triggers': results})


@automations_bp.route('/triggers', methods=['POST'])
@roles_required('admin')
def api_create_trigger():
    payload = request.get_json(silent=True) or {}
    try:
        trigger = AutomationTriggers(
            name=(payload.get('name') or '').strip(),
            trigger_name=(payload.get('trigger_name') or '').strip(),
            table_name=(payload.get('table_name') or '').strip(),
            table=(payload.get('table_name') or '').strip(),
            timing=(payload.get('timing') or 'AFTER').strip().upper(),
            events=(payload.get('events') or '').strip().upper(),
            trigger_function_parameters=(payload.get('function_parameters') or '').strip() or None,
            description=(payload.get('description') or '').strip() or None,
            display_weight=(payload.get('display_weight') or '').strip() or None,
        )
        db.session.add(trigger)
        db.session.commit()
        return jsonify({'status': 'ok', 'trigger': _serialize_trigger(trigger, 0)})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@automations_bp.route('/triggers/<int:trigger_id>', methods=['PATCH'])
@roles_required('admin')
def api_update_trigger(trigger_id):
    trigger = AutomationTriggers.query.get_or_404(trigger_id)
    payload = request.get_json(silent=True) or {}
    try:
        if 'name' in payload:
            trigger.name = (payload.get('name') or '').strip()
        if 'trigger_name' in payload:
            trigger.trigger_name = (payload.get('trigger_name') or '').strip()
        if 'table_name' in payload:
            trigger.table_name = (payload.get('table_name') or '').strip()
            trigger.table = trigger.table_name
        if 'timing' in payload:
            trigger.timing = (payload.get('timing') or '').strip().upper()
        if 'events' in payload:
            trigger.events = (payload.get('events') or '').strip().upper()
        if 'function_parameters' in payload:
            trigger.trigger_function_parameters = (payload.get('function_parameters') or '').strip() or None
        if 'description' in payload:
            trigger.description = (payload.get('description') or '').strip() or None
        if 'display_weight' in payload:
            trigger.display_weight = (payload.get('display_weight') or '').strip() or None
        db.session.commit()
        count = AutomationFunctions.query.filter_by(trigger_id=trigger.id).count()
        return jsonify({'status': 'ok', 'trigger': _serialize_trigger(trigger, count)})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@automations_bp.route('/triggers/<int:trigger_id>', methods=['DELETE'])
@roles_required('admin')
def api_delete_trigger(trigger_id):
    trigger = AutomationTriggers.query.get_or_404(trigger_id)
    try:
        if trigger.trigger_name and (trigger.table_name or trigger.table):
            drop_sql = build_disable_sql(
                trigger_name=trigger.trigger_name,
                table_name=trigger.table_name or trigger.table,
            )
            db.session.execute(text(drop_sql))
        db.session.delete(trigger)
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@automations_bp.route('/triggers/<int:trigger_id>/apply', methods=['POST'])
@roles_required('admin')
def api_apply_trigger(trigger_id):
    trigger = AutomationTriggers.query.get_or_404(trigger_id)
    functions = (
        AutomationFunctions.query.filter_by(trigger_id=trigger_id, active=True)
        .order_by(AutomationFunctions.display_sequence)
        .all()
    )
    try:
        for fn in functions:
            if not fn.sql or not fn.sql.strip():
                raise ValueError(f"Function '{fn.name}' is missing SQL.")
            db.session.execute(text(fn.sql))
        sql_statements = build_trigger_sql(
            trigger_name=trigger.trigger_name,
            table_name=trigger.table_name or trigger.table,
            timing=trigger.timing or 'AFTER',
            events=trigger.events or '',
            function_names=[f.function_name for f in functions],
            function_parameters=trigger.trigger_function_parameters,
        )
        for stmt in sql_statements:
            db.session.execute(text(stmt))
        trigger.enabled = True
        db.session.commit()
        count = AutomationFunctions.query.filter_by(trigger_id=trigger.id).count()
        return jsonify({'status': 'ok', 'trigger': _serialize_trigger(trigger, count)})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@automations_bp.route('/triggers/<int:trigger_id>/disable', methods=['POST'])
@roles_required('admin')
def api_disable_trigger(trigger_id):
    trigger = AutomationTriggers.query.get_or_404(trigger_id)
    try:
        drop_sql = build_disable_sql(
            trigger_name=trigger.trigger_name,
            table_name=trigger.table_name or trigger.table,
        )
        db.session.execute(text(drop_sql))
        trigger.enabled = False
        db.session.commit()
        count = AutomationFunctions.query.filter_by(trigger_id=trigger.id).count()
        return jsonify({'status': 'ok', 'trigger': _serialize_trigger(trigger, count)})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@automations_bp.route('/triggers/<int:trigger_id>/functions', methods=['GET'])
@roles_required('admin')
def api_list_functions(trigger_id):
    AutomationTriggers.query.get_or_404(trigger_id)
    functions = (
        AutomationFunctions.query.filter_by(trigger_id=trigger_id)
        .order_by(AutomationFunctions.display_sequence)
        .all()
    )
    return jsonify({'functions': [_serialize_function(f) for f in functions]})


@automations_bp.route('/triggers/<int:trigger_id>/functions', methods=['POST'])
@roles_required('admin')
def api_create_function(trigger_id):
    AutomationTriggers.query.get_or_404(trigger_id)
    payload = request.get_json(silent=True) or {}
    try:
        max_sequence = db.session.query(db.func.max(AutomationFunctions.display_sequence)).filter_by(trigger_id=trigger_id).scalar()
        next_sequence = (max_sequence + 1) if max_sequence is not None else 0
        fn = AutomationFunctions(
            name=(payload.get('name') or '').strip(),
            function_name=(payload.get('function_name') or '').strip(),
            description=(payload.get('description') or '').strip() or None,
            sql=(payload.get('sql') or '').strip() or None,
            active=bool(payload.get('active')),
            library=bool(payload.get('library')),
            trigger_id=trigger_id,
            display_sequence=next_sequence,
        )
        db.session.add(fn)
        db.session.commit()
        return jsonify({'status': 'ok', 'function': _serialize_function(fn)})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@automations_bp.route('/functions/<int:function_id>', methods=['PATCH'])
@roles_required('admin')
def api_update_function(function_id):
    fn = AutomationFunctions.query.get_or_404(function_id)
    payload = request.get_json(silent=True) or {}
    try:
        if 'name' in payload:
            fn.name = (payload.get('name') or '').strip()
        if 'function_name' in payload:
            fn.function_name = (payload.get('function_name') or '').strip()
        if 'description' in payload:
            fn.description = (payload.get('description') or '').strip() or None
        if 'sql' in payload:
            fn.sql = (payload.get('sql') or '').strip() or None
        if 'active' in payload:
            fn.active = bool(payload.get('active'))
        if 'library' in payload:
            fn.library = bool(payload.get('library'))
        if 'display_sequence' in payload:
            fn.display_sequence = payload.get('display_sequence')
        db.session.commit()
        return jsonify({'status': 'ok', 'function': _serialize_function(fn)})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@automations_bp.route('/functions/<int:function_id>', methods=['DELETE'])
@roles_required('admin')
def api_delete_function(function_id):
    fn = AutomationFunctions.query.get_or_404(function_id)
    try:
        db.session.delete(fn)
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


@automations_bp.route('/functions/<int:function_id>/toggle', methods=['POST'])
@roles_required('admin')
def api_toggle_function(function_id):
    fn = AutomationFunctions.query.get_or_404(function_id)
    try:
        fn.active = not bool(fn.active)
        db.session.commit()
        return jsonify({'status': 'ok', 'function': _serialize_function(fn)})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500


def reorder_trigger_functions(trigger_id: int, ordered_ids) -> int:
    """Number a trigger's functions 1..n in the given order (ids of other triggers are skipped).

    Shared by the reorder endpoint and the admin page operations. Does not commit.
    """
    seq = 1
    for fid in ordered_ids:
        try:
            fid_int = int(fid)
        except Exception:
            continue
        fn = AutomationFunctions.query.filter_by(id=fid_int, trigger_id=trigger_id).first()
        if fn:
            fn.display_sequence = seq
            seq += 1
    return seq - 1


@automations_bp.route('/triggers/<int:trigger_id>/functions/reorder', methods=['POST'])
@roles_required('admin')
def api_reorder_functions(trigger_id):
    payload = request.get_json(silent=True) or {}
    ordered_ids = payload.get('ordered_ids') or []
    if not isinstance(ordered_ids, list):
        return jsonify({'error': 'Invalid payload'}), 400
    try:
        reorder_trigger_functions(trigger_id, ordered_ids)
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
