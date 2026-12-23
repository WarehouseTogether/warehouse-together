"""Consolidate built-in groups without removing custom groups or their grants.

This data migration deliberately snapshots its policy rather than importing
mutable application permission definitions. Restore the pre-upgrade backup to
return to the old split memberships; a merged membership cannot be inferred.
"""

import hashlib
import json

from alembic import op
import sqlalchemy as sa

revision = "20261004_120001"
down_revision = "20260928_120001"
branch_labels = None
depends_on = None

BUILTIN_ROLES = {
    "admin": "Full access, including users, permissions and system administration.",
    "superuser": "Manage warehouse operations, stock control and warehouse setup.",
    "operative": "Receive, put away, replenish, pick, pack and ship warehouse stock.",
    "stock_control": "Daily warehouse work plus stock counts, adjustments, locks and quality control.",
}
LEGACY_ROLES = {
    "user": "operative",
    "Receiving": "operative",
    "receiver": "operative",
    "picker": "operative",
    "packer": "operative",
    "replenisher": "operative",
    "shipper": "operative",
    "inventory_controller": "stock_control",
    "supervisor": "superuser",
    "configurator": "superuser",
}

# Frozen shipped policy at revision 20261004_120001; do not import the current catalog here.
PAGE_ROLE_POLICY = {
    'Area_Zones': ['superuser'],
    'Areas': ['superuser'],
    'Create_Min_Max': ['superuser'],
    'Replenishment Queue': ['operative', 'stock_control', 'superuser'],
    'Zones': ['superuser'],
    'add_carrier': ['superuser'],
    'add_carrier_account': ['superuser'],
    'add_carrier_service': ['superuser'],
    'add_client': ['superuser'],
    'add_inbound_asn': ['operative', 'stock_control', 'superuser'],
    'add_inbound_shipment': ['operative', 'stock_control', 'superuser'],
    'add_item': ['superuser'],
    'add_item_uom': ['superuser'],
    'add_journey': ['operative', 'stock_control', 'superuser'],
    'add_location_type': ['superuser'],
    'add_orderline': ['superuser'],
    'add_outbound_shipment': ['operative', 'stock_control', 'superuser'],
    'add_owner': ['superuser'],
    'add_po_line': ['operative', 'stock_control', 'superuser'],
    'add_receiving_slot': ['operative', 'stock_control', 'superuser'],
    'add_return_line': ['superuser'],
    'add_scheduled_inbound_shipment': ['operative', 'stock_control', 'superuser'],
    'add_uom': ['superuser'],
    'add_user_to_group': ['admin'],
    'add_zone_to_area': ['superuser'],
    'allocate_order': ['stock_control', 'superuser'],
    'allocation_queue': ['stock_control', 'superuser'],
    'allocation_template_rules': ['superuser'],
    'allocation_templates': ['superuser'],
    'allocations': ['stock_control', 'superuser'],
    'archive_item': ['superuser'],
    'associate_reason_code': ['superuser'],
    'below_min_max': ['stock_control', 'superuser'],
    'bom_create': ['superuser'],
    'bom_edit': ['superuser'],
    'bom_line_add': ['superuser'],
    'bom_line_edit': ['superuser'],
    'bom_lines': ['superuser'],
    'boms': ['superuser'],
    'cancel_return': ['superuser'],
    'carrier_accounts': ['superuser'],
    'carrier_services': ['superuser'],
    'carriers': ['superuser'],
    'change_priority': ['stock_control', 'superuser'],
    'clients': ['superuser'],
    'close_return': ['superuser'],
    'complete_container_putaway': ['operative', 'stock_control', 'superuser'],
    'complete_putaway': ['operative', 'stock_control', 'superuser'],
    'condition_codes': ['superuser'],
    'confirm_inbound_shipment_po_line': ['operative', 'stock_control', 'superuser'],
    'count_history': ['stock_control', 'superuser'],
    'count_submission_lines': ['stock_control', 'superuser'],
    'count_task_queue': ['stock_control', 'superuser'],
    'count_variances': ['stock_control', 'superuser'],
    'create_allocation_template': ['superuser'],
    'create_area': ['superuser'],
    'create_condition_code': ['superuser'],
    'create_location': ['superuser'],
    'create_location_bulk': ['superuser'],
    'create_location_single': ['superuser'],
    'create_order': ['superuser'],
    'create_po': ['operative', 'stock_control', 'superuser'],
    'create_reason_code': ['superuser'],
    'create_reason_code_type': ['superuser'],
    'create_return': ['superuser'],
    'create_zone': ['superuser'],
    'edit_allocation_template': ['superuser'],
    'edit_carrier': ['superuser'],
    'edit_carrier_account': ['superuser'],
    'edit_carrier_service': ['superuser'],
    'edit_client': ['superuser'],
    'edit_condition_code': ['superuser'],
    'edit_inbound_shipment': ['operative', 'stock_control', 'superuser'],
    'edit_item': ['superuser'],
    'edit_journey': ['operative', 'stock_control', 'superuser'],
    'edit_location': ['superuser'],
    'edit_location_geometry': ['superuser'],
    'edit_location_lock': ['stock_control', 'superuser'],
    'edit_location_type': ['superuser'],
    'edit_min_max': ['superuser'],
    'edit_order': ['superuser'],
    'edit_outbound_shipment': ['operative', 'stock_control', 'superuser'],
    'edit_owner': ['superuser'],
    'edit_po_line': ['operative', 'stock_control', 'superuser'],
    'edit_reason_code': ['superuser'],
    'edit_reason_code_type': ['superuser'],
    'edit_receiving_slot': ['operative', 'stock_control', 'superuser'],
    'edit_return': ['superuser'],
    'edit_uom': ['superuser'],
    'frm_add_area_zone': ['superuser'],
    'frm_add_barcode': ['superuser'],
    'frm_allocation_diagnosis': ['stock_control', 'superuser'],
    'frm_create_container': ['superuser'],
    'frm_create_equipment': ['superuser'],
    'frm_create_user_group': ['admin'],
    'frm_create_wave': ['superuser'],
    'frm_purchase_order_close': ['operative', 'stock_control', 'superuser'],
    'frm_purchase_order_edit': ['operative', 'stock_control', 'superuser'],
    'frm_remove_problem_order_from_wave': ['superuser'],
    'frm_retry_problem_line': ['superuser'],
    'frm_retry_problem_order': ['superuser'],
    'frm_set_user_homepage': ['admin'],
    'inbound_asns': ['operative', 'stock_control', 'superuser'],
    'inbound_process_overview': ['operative', 'stock_control', 'superuser'],
    'inbound_schedule': ['operative', 'stock_control', 'superuser'],
    'inbound_shipment_lines': ['operative', 'stock_control', 'superuser'],
    'inbound_shipments': ['operative', 'stock_control', 'superuser'],
    'inspect_stock': ['stock_control', 'superuser'],
    'inspection_assignment_edit': ['superuser'],
    'inspection_assignments': ['superuser'],
    'inspection_configuration': ['superuser'],
    'inspection_profile_activate': ['superuser'],
    'inspection_profile_add': ['superuser'],
    'inspection_profile_edit': ['superuser'],
    'inspection_step_edit': ['superuser'],
    'inspection_steps': ['superuser'],
    'inspection_type_edit': ['superuser'],
    'inspection_types': ['superuser'],
    'inventory_by_location': ['operative', 'stock_control', 'superuser'],
    'inventory_by_product': ['operative', 'stock_control', 'superuser'],
    'inventory_change_condition': ['stock_control', 'superuser'],
    'inventory_conditions': ['stock_control', 'superuser'],
    'inventory_receipt_lines': ['operative', 'stock_control', 'superuser'],
    'item_barcodes': ['superuser'],
    'item_details': ['superuser'],
    'item_uom': ['superuser'],
    'items': ['superuser'],
    'itl': ['stock_control', 'superuser'],
    'journey_action': ['operative', 'stock_control', 'superuser'],
    'journey_load_plan': ['operative', 'stock_control', 'superuser'],
    'journey_loading_worksheet': ['operative', 'stock_control', 'superuser'],
    'journeys': ['operative', 'stock_control', 'superuser'],
    'lbl_licence_plate': ['operative', 'stock_control', 'superuser'],
    'location_lock_detail': ['stock_control', 'superuser'],
    'location_lock_status': ['stock_control', 'superuser'],
    'location_locks': ['stock_control', 'superuser'],
    'location_types': ['superuser'],
    'locations': ['superuser'],
    'lock_location': ['stock_control', 'superuser'],
    'open_returns': ['superuser'],
    'order_allocation_status': ['superuser'],
    'order_flo': ['superuser'],
    'order_headers': ['superuser'],
    'order_lines': ['superuser'],
    'order_lines_workbench': ['superuser'],
    'orderline_allocation_status': ['stock_control', 'superuser'],
    'out_of_stock_products': ['stock_control', 'superuser'],
    'outbound_shipment_lines': ['operative', 'stock_control', 'superuser'],
    'outbound_shipments': ['operative', 'stock_control', 'superuser'],
    'overview_flow': ['operative', 'stock_control', 'superuser'],
    'owners': ['superuser'],
    'pack_bench': ['operative', 'stock_control', 'superuser'],
    'pack_in_containers': ['operative', 'stock_control', 'superuser'],
    'pack_out_containers': ['operative', 'stock_control', 'superuser'],
    'pick_tasks': ['operative', 'stock_control', 'superuser'],
    'plan_outbound_shipment': ['operative', 'stock_control', 'superuser'],
    'po_receiving_worksheet': ['operative', 'stock_control', 'superuser'],
    'problem_order_lines': ['superuser'],
    'problem_orders': ['superuser'],
    'products_without_pickface': ['stock_control', 'superuser'],
    'purchase_order_lines': ['operative', 'stock_control', 'superuser'],
    'purchase_orders': ['operative', 'stock_control', 'superuser'],
    'qc_history': ['stock_control', 'superuser'],
    'qc_in_progress': ['stock_control', 'superuser'],
    'qc_queue': ['stock_control', 'superuser'],
    'reason_code_usage': ['superuser'],
    'reason_code_usage_detail': ['superuser'],
    'reason_codes': ['superuser'],
    'receipt_attributes': ['operative', 'stock_control', 'superuser'],
    'receipts': ['operative', 'stock_control', 'superuser'],
    'receive_all_po': ['operative', 'stock_control', 'superuser'],
    'receiving_slots': ['operative', 'stock_control', 'superuser'],
    'release_location_lock': ['stock_control', 'superuser'],
    'replenishment_rules': ['superuser'],
    'return_authorisation_history': ['operative', 'stock_control', 'superuser'],
    'return_lines': ['superuser'],
    'return_lines_workbench': ['superuser'],
    'return_receipt_history': ['operative', 'stock_control', 'superuser'],
    'returns_overview': ['superuser'],
    'schedule_existing_inbound_shipment': ['operative', 'stock_control', 'superuser'],
    'select_inbound_shipment_po': ['operative', 'stock_control', 'superuser'],
    'select_inbound_shipment_po_line': ['operative', 'stock_control', 'superuser'],
    'ship_outbound_shipment': ['operative', 'stock_control', 'superuser'],
    'stock_conditions': ['stock_control', 'superuser'],
    'stock_for_putaway': ['operative', 'stock_control', 'superuser'],
    'suspense_resolve': ['stock_control', 'superuser'],
    'suspense_workbench': ['stock_control', 'superuser'],
    'tbl_container_types': ['superuser'],
    'tbl_containers': ['stock_control', 'superuser'],
    'unallocated_orders': ['stock_control', 'superuser'],
    'unplanned_outbound_work': ['operative', 'stock_control', 'superuser'],
    'uom_master': ['superuser'],
    'user_groups': ['admin'],
    'users': ['admin'],
    'users_in_groups_list': ['admin'],
    'view_equipment': ['superuser'],
    'view_item': ['operative', 'stock_control', 'superuser'],
    'view_item_details': ['operative', 'stock_control', 'superuser'],
    'view_move_tasks': ['stock_control', 'superuser'],
    'view_open_replens': ['operative', 'stock_control', 'superuser'],
    'view_order_header': ['stock_control', 'superuser'],
    'view_pick_tasks': ['stock_control', 'superuser'],
    'view_wave_profiles': ['admin'],
    'view_waves': ['superuser'],
    'warehouse_3d': ['superuser'],
    'warehouse_3d_locations': ['superuser'],
    'wave_lines': ['superuser'],
    'wave_order_selection': ['superuser'],
    'wave_orders': ['superuser'],
    'wave_profile_edit': ['admin'],
    'wave_profile_new': ['admin'],
    'work_order_complete': ['stock_control', 'superuser'],
    'work_order_completion_transactions': ['stock_control', 'superuser'],
    'work_order_completions': ['stock_control', 'superuser'],
    'work_order_create': ['stock_control', 'superuser'],
    'work_order_edit': ['stock_control', 'superuser'],
    'work_order_requirements': ['stock_control', 'superuser'],
    'work_orders': ['stock_control', 'superuser'],
}
PROCESS_ROLE_POLICY = {
    'Inspection/inspect_stock.py': ['admin', 'stock_control', 'superuser'],
    'Move/Move_Loose_Stock.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Move/bin_to_bin_move.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Move/move_lp.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Move/single_step_replen.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Picking/Container_Picking.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Picking/bulk_picking.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Picking/trolley_scan_and_link_containers.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Receive/BlindReceive.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Receive/close_purchase_order.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Receive/inbound_arrival.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Receive/receive_asn.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Receive/receive_delivery.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Receive/receive_purchase_order.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Shipping/add_containers_to_shipment.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Shipping/create_outbound_shipment.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Shipping/directed_loading.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Shipping/ship_outbound_shipment.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Stock/inventory_adjustment.py': ['admin', 'stock_control', 'superuser'],
    'Stock/location_count.py': ['admin', 'stock_control', 'superuser'],
    'Stock/stock_enquiry.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Utilities/Change_Equipment.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Utilities/assign_parent_container.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Utilities/drop_equipment.py': ['admin', 'operative', 'stock_control', 'superuser'],
    'Utilities/print_label.py': ['admin', 'operative', 'stock_control', 'superuser'],
}
INSTALL_ROLE_POLICY = {
    'Move/Move_Loose_Stock.py::1. Inbound/2. Put Away/2. Move Loose': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
    'Move/move_lp.py::1. Inbound/2. Put Away/1. Put Away LP': ['admin', 'operative', 'stock_control', 'superuser'],
    'Move/move_lp.py::4. Pack/2. Move Cage': ['admin', 'operative', 'stock_control', 'superuser'],
    'Move/move_lp.py::9. Admin/1. Move Picked Totes': ['admin', 'superuser'],
    'Move/single_step_replen.py::2. Replenish/1. Single Step Replenish': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
    'Picking/Container_Picking.py::3. Pick/1. Container Picking': ['admin', 'operative', 'stock_control', 'superuser'],
    'Picking/bulk_picking.py::3. Pick/2. Bulk Picking': ['admin', 'operative', 'stock_control', 'superuser'],
    'Receive/BlindReceive.py::1. Inbound/1. Receive/4. Blind Receive': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
    'Receive/receive_asn.py::1. Inbound/1. Receive/2. Receive ASN': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
    'Receive/receive_delivery.py::1. Inbound/1. Receive/3. Pre-Advised Receipt': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
    'Receive/receive_purchase_order.py::1. Inbound/1. Receive/1. Purchase Order Receive': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
    'Receive/receive_purchase_order.py::1. Inbound/3. Returns/1. Receive Return': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
    'Shipping/add_containers_to_shipment.py::5. Ship/2. Add Containers To Shipment': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
    'Shipping/create_outbound_shipment.py::5. Ship/1. Create Shipment': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
    'Shipping/ship_outbound_shipment.py::5. Ship/3. Ship Shipment': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
    'Stock/inventory_adjustment.py::8. Other/2. Inventory/1.Inventory Adjustment': [
        'admin',
        'stock_control',
        'superuser',
    ],
    'Stock/location_count.py::8. Other/2. Inventory/2. Location Count': ['admin', 'stock_control', 'superuser'],
    'Utilities/Change_Equipment.py::8. Other/1. Change Equipment': ['admin', 'operative', 'stock_control', 'superuser'],
    'Utilities/assign_parent_container.py::4. Pack/1. Pack Parcel To Cage': [
        'admin',
        'operative',
        'stock_control',
        'superuser',
    ],
}


def _hash(payload):
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _permission_groups(names):
    result = set()
    for name in names:
        mapped = LEGACY_ROLES.get(name, name)
        result.add(mapped)
        if name in LEGACY_ROLES:
            if mapped == "operative":
                result.update({"stock_control", "superuser"})
            elif mapped == "stock_control":
                result.add("superuser")
    return result


def consolidate(connection, public_schema="public", engine_schema="engine"):
    """Run against real tables; schema arguments allow isolated upgrade tests."""
    metadata = sa.MetaData()

    def table(name, schema):
        return sa.Table(name, metadata, schema=schema, autoload_with=connection)

    roles = table("role", public_schema)
    users = table("roles_users", public_schema)
    pages = table("pages", engine_schema)
    page_links = table("page_permissions", engine_schema)
    processes = table("handset_processes", engine_schema)
    installs = table("handset_process_installs", engine_schema)
    install_links = table("roles_handset_process_installs", engine_schema)
    role_ids = dict(connection.execute(sa.select(roles.c.name, roles.c.id)).all())
    previous_ids = dict(role_ids)
    for name, description in BUILTIN_ROLES.items():
        if name not in role_ids:
            role_ids[name] = connection.execute(
                roles.insert().values(name=name, description=description).returning(roles.c.id)
            ).scalar_one()
        else:
            connection.execute(roles.update().where(roles.c.id == role_ids[name]).values(description=description))

    old_ids = {role_ids[name] for name in LEGACY_ROLES if name in role_ids}
    managed_ids = old_ids | {role_ids[name] for name in BUILTIN_ROLES}
    names_by_id = {value: key for key, value in role_ids.items()}

    # Keep an already present target membership once even if several old roles
    # map to it. Do not silently assign a default to a roleless account.
    memberships = set(connection.execute(sa.select(users.c.user_id, users.c.role_id)).all())
    for user_id, role_id in sorted(memberships, key=lambda row: (row[0] or 0, row[1] or 0)):
        name = names_by_id.get(role_id)
        if name in LEGACY_ROLES:
            target = role_ids[LEGACY_ROLES[name]]
            if (user_id, target) not in memberships:
                connection.execute(users.insert().values(user_id=user_id, role_id=target))
                memberships.add((user_id, target))
    connection.execute(users.delete().where(users.c.role_id.in_(old_ids)))

    def linked_names(links, column, record_id):
        ids = connection.execute(sa.select(links.c.role_id).where(column == record_id)).scalars()
        return {names_by_id[role_id] for role_id in ids if role_id in names_by_id}

    def replace_managed(links, column, record_id, desired):
        connection.execute(links.delete().where(column == record_id, links.c.role_id.in_(managed_ids)))
        for name in sorted(desired):
            if name in BUILTIN_ROLES:
                connection.execute(links.insert().values({column.name: record_id, "role_id": role_ids[name]}))

    for page_id, name in connection.execute(sa.select(pages.c.id, pages.c.name)):
        assigned = linked_names(page_links, page_links.c.page_id, page_id)
        managed = assigned.intersection(set(BUILTIN_ROLES) | set(LEGACY_ROLES))
        if managed:
            desired = PAGE_ROLE_POLICY.get(name, _permission_groups(managed))
            replace_managed(page_links, page_links.c.page_id, page_id, desired)

    # A role-only upgrade must not turn an otherwise unchanged managed install
    # into a catalog conflict. Advance its recorded hash only if the complete
    # pre-migration live payload matched the recorded baseline, either in full
    # or with only newly added custom grants removed. The latter proves that
    # the only drift was an additive permission customization we preserve.
    # Other local settings/permission drift remains a normal catalog conflict.
    state = None
    if sa.inspect(connection).has_table("engine_setup_catalog_state", schema=engine_schema):
        state = table("engine_setup_catalog_state", engine_schema)
    process_state = None
    if sa.inspect(connection).has_table("handset_process_catalog_state", schema=engine_schema):
        process_state = table("handset_process_catalog_state", engine_schema)
    process_rows = {row["id"]: row for row in connection.execute(sa.select(processes)).mappings()}
    for install in connection.execute(sa.select(installs)).mappings():
        install_id = install["id"]
        process = process_rows.get(install["process_id"])
        assigned = linked_names(install_links, install_links.c.install_id, install_id)
        managed = assigned.intersection(set(BUILTIN_ROLES) | set(LEGACY_ROLES))
        if not managed:
            continue
        script = process["script_location"] if process else None
        desired = PROCESS_ROLE_POLICY.get(script, _permission_groups(managed))
        key = f"{process['process_key'] or script}::{install['menu_path']}" if process else None
        desired = INSTALL_ROLE_POLICY.get(f"{script}::{install['menu_path']}", desired)
        payload = {
            "menu_path": install["menu_path"],
            "display_name": install["display_name"],
            "sort_order": install["sort_order"],
            "active": install["active"],
            "settings": install["settings"] or {},
            "roles": sorted(assigned, key=str.casefold),
        }
        if "category" in install:
            payload["category"] = install["category"]
        before_hashes = {_hash(payload), _hash(dict(payload, roles=sorted(managed, key=str.casefold)))}
        process_payload = None
        if process_state is not None and process:
            process_payload = {
                "name": str(install["display_name"] or ""),
                "description": str(process["description"] or ""),
                "category": str(process["category"] or ""),
                "default_menu_path": str(install["menu_path"] or ""),
                "script_location": str(script or ""),
                "process_key": str(process["process_key"] or ""),
                "settings": dict(install["settings"] or {}),
                "active": bool(install["active"]),
                "is_template": bool(process["is_template"]),
                "is_library": bool(process["is_library"]),
                "sort_order": int(install["sort_order"] or 0),
                "roles": sorted(assigned, key=str.casefold),
            }
            process_before_hashes = {
                _hash(process_payload),
                _hash(dict(process_payload, roles=sorted(managed, key=str.casefold))),
            }
        replace_managed(install_links, install_links.c.install_id, install_id, desired)
        if state is not None and process:
            payload["roles"] = sorted((assigned - managed) | set(desired), key=str.casefold)
            connection.execute(
                state.update()
                .where(
                    state.c.item_type == "handset_install",
                    state.c.item_key == key,
                    state.c.metadata_hash.in_(before_hashes),
                )
                .values(metadata_hash=_hash(payload))
            )
        if process_payload is not None:
            process_payload["roles"] = sorted((assigned - managed) | set(desired), key=str.casefold)
            connection.execute(
                process_state.update()
                .where(
                    process_state.c.script_location == script,
                    process_state.c.install_id == install_id,
                    process_state.c.metadata_hash.in_(process_before_hashes),
                )
                .values(metadata_hash=_hash(process_payload))
            )

    connection.execute(roles.delete().where(roles.c.id.in_(old_ids)))
    return {
        "merged_groups": sorted(set(previous_ids).intersection(LEGACY_ROLES)),
        "built_in_groups": list(BUILTIN_ROLES),
    }


def upgrade():
    consolidate(op.get_bind())


def downgrade():
    raise RuntimeError("Group memberships were consolidated. Restore the pre-upgrade backup to recover the old groups.")
