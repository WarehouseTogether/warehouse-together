"""Give each wave its own order-line quantity and durable work links.

Revision ID: 20261018_120001
Revises: 20261010_120001
"""
from collections import defaultdict
import json
import re

from alembic import op
import sqlalchemy as sa

revision = '20261018_120001'
down_revision = '20261010_120001'
branch_labels = None
depends_on = None


def _existing_assignments(connection):
    """Infer only unambiguous old ownership; never duplicate a line's target."""
    memberships = defaultdict(set)
    targets = {}
    for row in connection.execute(sa.text('''
        SELECT ol.id, ol.fulfilment_quantity, wo.wave_id
        FROM wms.wave_orders wo JOIN wms.orderlines ol ON ol.order_id = wo.order_id
    ''')).mappings():
        memberships[row['id']].add(row['wave_id'])
        targets[row['id']] = row['fulfilment_quantity']
    cancelled_waves = {row['id'] for row in connection.execute(sa.text('''
        SELECT id FROM wms.waves WHERE cancelled_at IS NOT NULL OR upper(status) = 'CANCELLED'
    ''')).mappings()}
    evidence = defaultdict(set)
    for row in connection.execute(sa.text('''
        SELECT DISTINCT d.orderline_id, h.reference
        FROM wms.task_detail d JOIN wms.task_header h ON h.id = d.task_header_id
        WHERE h.task_type IN ('PICK', 'MULTI_PICK')
          AND d.orderline_id IS NOT NULL AND h.reference ~ '^WAVE_[0-9]+_'
    ''')).mappings():
        wave_id = int(re.match(r'^WAVE_(\d+)_', row['reference']).group(1))
        if wave_id not in memberships[row['orderline_id']]:
            raise RuntimeError(f"Pick history outside wave membership: {row['orderline_id']} / wave {wave_id}")
        evidence[row['orderline_id']].add(wave_id)
    assignments, ambiguous = [], []
    for line_id, waves in sorted(memberships.items()):
        owners = evidence[line_id]
        if len(waves) == 1:
            owner = next(iter(waves))
        elif len(owners) == 1:
            # An unused old membership owns no work. The evidenced wave keeps
            # the target; do not create another commitment for the empty link.
            owner = next(iter(owners))
        else:
            ambiguous.append(line_id)
            continue
        quantity = targets[line_id]
        if owner in cancelled_waves:
            has_work = connection.execute(sa.text('''
                SELECT EXISTS (SELECT 1 FROM wms.allocations WHERE orderline_id = :line
                               AND status = 'ALLOCATED')
                    OR EXISTS (SELECT 1 FROM wms.outbound_shipment_lines WHERE orderline_id = :line
                               AND status IN ('OPEN', 'SHIPPED'))
                    OR EXISTS (SELECT 1 FROM wms.task_detail d JOIN wms.task_header h ON h.id = d.task_header_id
                               WHERE d.orderline_id = :line AND d.actual_quantity > 0
                                 AND h.task_type IN ('PICK', 'MULTI_PICK'))
            '''), {'line': line_id}).scalar()
            if has_work:
                raise RuntimeError(f'Cancelled wave {owner} has unresolved fulfilment history for {line_id}')
            quantity = 0
        assignments.append({'wave_id': owner, 'orderline_id': line_id, 'quantity': quantity})
    if ambiguous:
        raise RuntimeError('Cannot infer historical wave quantities for: ' + ', '.join(ambiguous[:30]))
    return assignments


def _mark_picked_allocations(connection):
    """Keep destination stock picked after old partial/short allocation splits.

    A partial detail may reference either its picked slice or the unpicked
    source remainder. Match the current stock to the pick destination rather
    than treating every allocation of that order line as picked.
    """
    connection.execute(sa.text('''
        UPDATE wms.allocations a SET picked_at = picked.picked_at
        FROM (
            SELECT a.id, max(coalesce(i.last_moved, h.completed_at, h.creation_date, a.allocation_date, now())) picked_at
            FROM wms.allocations a JOIN wms.inventory i ON i.id = a.inventory_id
            JOIN wms.task_detail d ON d.orderline_id = a.orderline_id
            JOIN wms.task_header h ON h.id = d.task_header_id
            LEFT JOIN wms.containers c ON c.id = i.container_id
            WHERE a.status = 'ALLOCATED' AND d.actual_quantity > 0
              AND h.task_type IN ('PICK', 'MULTI_PICK')
              AND (
                  (d.allocation_id = a.id AND d.status = 'COMPLETE' AND d.actual_quantity >= a.quantity)
                  OR (
                      (i.location_id, i.container_id) IS DISTINCT FROM (d.from_location_id, d.from_container_id)
                      AND (
                          (d.allocation_id = a.id AND d.actual_quantity >= a.quantity)
                          OR i.container_id IN (d.to_container_id, h.container_id)
                          OR c.packed_from_container_id IN (d.to_container_id, h.container_id)
                          OR (d.to_container_id IS NULL AND h.container_id IS NULL
                              AND d.to_location_id IS NOT NULL AND i.location_id = d.to_location_id)
                      )
                  )
              )
            GROUP BY a.id
        ) picked WHERE a.id = picked.id
    '''))
    # Closed cartons also prove picking when their allocation was split away
    # from its original task and the source tote has since been cleared.
    connection.execute(sa.text('''
        UPDATE wms.allocations a SET picked_at = coalesce(i.last_moved, a.allocation_date, now())
        FROM wms.inventory i JOIN wms.containers c ON c.id = i.container_id
        WHERE a.inventory_id = i.id AND a.status = 'ALLOCATED'
          AND c.packing_close IS NOT NULL AND a.picked_at IS NULL
    '''))


def upgrade():
    connection = op.get_bind()
    assignments = _existing_assignments(connection)
    op.create_table(
        'wave_orderlines',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('wave_id', sa.BigInteger(), sa.ForeignKey('wms.waves.id'), nullable=False),
        sa.Column('orderline_id', sa.String(), sa.ForeignKey('wms.orderlines.id'), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('settled_at', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('wave_id', 'orderline_id', name='uq_wave_orderlines_wave_line'),
        sa.CheckConstraint('quantity >= 0', name='ck_wave_assignment_nonnegative'),
        schema='wms',
    )
    op.create_index('ix_wave_orderlines_orderline_id', 'wave_orderlines', ['orderline_id'], schema='wms')
    if assignments:
        connection.execute(sa.text('''
            INSERT INTO wms.wave_orderlines (wave_id, orderline_id, quantity, created_at)
            VALUES (:wave_id, :orderline_id, :quantity,
                    coalesce((SELECT created_at FROM wms.waves WHERE id = :wave_id), now()))
        '''), assignments)
    for table in ('allocation_queue', 'allocations', 'task_detail', 'outbound_shipment_lines', 'orderline_quantity_adjustments'):
        op.add_column(table, sa.Column('wave_assignment_id', sa.BigInteger(), nullable=True), schema='wms')
        op.create_foreign_key(f'fk_{table}_wave_assignment', table, 'wave_orderlines', ['wave_assignment_id'], ['id'], source_schema='wms', referent_schema='wms')
        op.create_index(f'ix_wms_{table}_wave_assignment_id', table, ['wave_assignment_id'], schema='wms')
        # Existing generic order changes cannot be attributed to a particular
        # assignment without evidence. New accepted shorts save their own link.
        if table == 'orderline_quantity_adjustments':
            continue
        # Existing rows now have exactly one inferred assignment per line.
        connection.execute(sa.text(f'''
            UPDATE wms.{table} r SET wave_assignment_id = a.id
            FROM wms.wave_orderlines a WHERE a.orderline_id = r.orderline_id
        '''))
    op.add_column('task_header', sa.Column('wave_id', sa.BigInteger(), nullable=True), schema='wms')
    op.create_foreign_key('fk_task_header_wave', 'task_header', 'waves', ['wave_id'], ['id'], source_schema='wms', referent_schema='wms')
    op.create_index('ix_wms_task_header_wave_id', 'task_header', ['wave_id'], schema='wms')
    mixed = connection.execute(sa.text('''
        SELECT d.task_header_id FROM wms.task_detail d
        JOIN wms.wave_orderlines a ON a.id = d.wave_assignment_id
        GROUP BY d.task_header_id HAVING count(DISTINCT a.wave_id) > 1 LIMIT 20
    ''')).scalars().all()
    if mixed:
        raise RuntimeError(f'Pick headers contain work from multiple waves: {mixed}')
    connection.execute(sa.text('''
        UPDATE wms.task_header h SET wave_id = owned.wave_id
        FROM (SELECT d.task_header_id, min(a.wave_id) wave_id
              FROM wms.task_detail d JOIN wms.wave_orderlines a ON a.id = d.wave_assignment_id
              GROUP BY d.task_header_id) owned
        WHERE h.id = owned.task_header_id AND h.task_type IN ('PICK', 'MULTI_PICK')
    '''))
    op.add_column('allocations', sa.Column('picked_at', sa.DateTime(timezone=True)), schema='wms')
    _mark_picked_allocations(connection)
    op.add_column('waves', sa.Column('closed_at', sa.DateTime(timezone=True)), schema='wms')
    op.add_column('waves', sa.Column('close_reason', sa.Text()), schema='wms')
    op.drop_index('uq_wms_allocation_queue_active_orderline', table_name='allocation_queue', schema='wms')
    op.create_index('uq_wms_allocation_queue_active_orderline', 'allocation_queue', ['orderline_id'], unique=True, schema='wms', postgresql_where=sa.text("orderline_id IS NOT NULL AND wave_assignment_id IS NULL AND status IN ('UNPROCESSED', 'PROCESSING', 'FAILED')"))
    op.create_index('uq_wms_allocation_queue_active_assignment', 'allocation_queue', ['wave_assignment_id'], unique=True, schema='wms', postgresql_where=sa.text("wave_assignment_id IS NOT NULL AND status IN ('UNPROCESSED', 'PROCESSING', 'FAILED')"))
    # Convert saved selection configuration once; runtime supports only the new
    # SELECT contract. The aliases preserve the meaning of existing predicates.
    profiles = connection.execute(sa.text('SELECT id, filter_sql FROM wms.wave_profiles')).mappings().all()
    for profile in profiles:
        predicate = (profile['filter_sql'] or '').strip()
        if predicate and not re.match(r'^(SELECT|WITH)\b', predicate, re.I):
            predicate = re.sub(r'\borders\.id\b', 'orders.order_id', predicate, flags=re.I)
            query = 'SELECT orderline_id FROM wave_candidates orders WHERE ' + predicate
            connection.execute(sa.text('UPDATE wms.wave_profiles SET filter_sql = :sql WHERE id = :id'), {'sql': query, 'id': profile['id']})
    from Web.engine.lifecycle.config import DEFAULT_LIFECYCLE_CONFIG
    # Preserve order rules; old whole-order wave signals cannot govern the new
    # quantity assignments. Replace only the wave rule section.
    setting = connection.execute(sa.text("SELECT value FROM engine.global_settings WHERE key = 'lifecycle_config'")).scalar()
    if setting:
        config = json.loads(setting)
        config['wave'] = DEFAULT_LIFECYCLE_CONFIG['wave']
        connection.execute(sa.text("UPDATE engine.global_settings SET value = :value WHERE key = 'lifecycle_config'"), {'value': json.dumps(config)})
    op.drop_table('wave_orders', schema='wms')
    from Web.engine.waves.demand import install_assignment_demand_views
    install_assignment_demand_views(connection)


def downgrade():
    raise RuntimeError('Quantity assignments cannot be merged into whole-order membership safely; restore the pre-migration database backup.')
