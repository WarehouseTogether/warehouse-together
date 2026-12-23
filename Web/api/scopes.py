"""Capabilities for integration keys, with explicit data-scope support.

Legacy keys have NULL scopes and preserve their previous access. Restricted
keys fail closed on UI/admin routes and resources without scoped contracts.
"""

from flask import abort, g, has_request_context, request
from sqlalchemy import and_, or_, false, select

from Web.database import db


RESOURCE_CAPABILITIES = {
    "products": "products", "uoms": "products", "owners": "partners", "clients": "partners",
    "orders": "orders", "inbound-orders": "receiving",
    "inbound-shipments": "receiving", "receiving-slots": "receiving", "receipts": "receiving",
    "inventory": "inventory", "serials": "inventory", "move": "inventory", "containers": "inventory", "container-types": "inventory",
    "counts": "inventory", "inspections": "inventory", "replenishments": "inventory",
    "locations": "locations", "location-types": "locations", "location-locks": "locations",
    "zones": "locations", "areas": "locations", "area-zones": "locations", "directed-move": "inventory",
    "allocations": "allocations", "waves": "waves", "wave-profiles": "waves",
    "tasks": "tasks", "task-details": "tasks", "equipment": "tasks", "equipment-types": "tasks",
    "outbound-shipments": "shipping", "journeys": "shipping",
    "boms": "production", "work-orders": "production",
    "printers": "printing", "printables": "printing", "print": "printing", "print-jobs": "printing",
    "events": "events", "inventory-snapshots": "inventory",
    "reason-codes": "reference", "reason-code-types": "reference", "condition-codes": "reference",
    "lookups": "reference", "sequences": "admin", "engine": "admin", "lifecycle": "admin",
    "users": "admin", "roles": "admin", "logs": "admin",
}
CAPABILITIES = sorted({f"{name}:{action}" for name in set(RESOURCE_CAPABILITIES.values()) | {"print-worker"}
                       for action in ("read", "write")} | {"waves:diagnose"})


def current_key():
    return getattr(g, "api_key", None) if has_request_context() else None


def is_data_scoped():
    key = current_key()
    return key is not None and (getattr(key, "client_ids", None) is not None or getattr(key, "owner_ids", None) is not None)


def check_capability(capability):
    key = current_key()
    scopes = getattr(key, "scopes", None) if key is not None else None
    if scopes is None:
        return
    family = capability.split(":", 1)[0]
    if capability not in scopes and f"{family}:*" not in scopes and "*" not in scopes:
        abort(403, description=f"API key requires {capability}")


def check_request_capability():
    """Apply resource capabilities even to read handlers and legacy adapters."""
    if current_key() is None:
        return
    parts = request.path.strip("/").split("/")
    resource = parts[1] if len(parts) > 1 and parts[0] == "api" else None
    if resource == "printing":
        capability = "print-worker:read" if request.method in {"GET", "HEAD"} else "print-worker:write"
    else:
        family = RESOURCE_CAPABILITIES.get(resource, "admin")
        action = "read" if request.method in {"GET", "HEAD", "OPTIONS"} else "write"
        capability = f"{family}:{action}"
        # Bulk clustering can read wave signals without general administration access.
        if (action == "read" and parts[:4] == ["api", "lifecycle", "diagnose", "waves"]
                and len(parts) == 5 and "waves:diagnose" in (getattr(current_key(), "scopes", None) or ())):
            capability = "waves:diagnose"
    check_capability(capability)
    if is_data_scoped():
        # These read contracts apply scope_query to every exposed collection
        # and parent detail. Other surfaces cannot safely infer tenant scope.
        supported = {"products", "owners", "clients", "inventory", "receipts", "orders",
                     "inbound-orders", "events"}
        if request.method not in {"GET", "HEAD"} or resource not in supported:
            abort(403, description="This operation is not available to client/owner-restricted keys")
        # Scoped reads are installed centrally, including nested relationship
        # loads, so legacy detail routes cannot bypass a collection filter.
        install_scope_loader()


def _owner_predicate(column):
    from Web.models import Owners
    key = current_key()
    # Core columns keep ORM loader criteria from recursively scoping the
    # authorization subquery that defines those same criteria.
    clauses = []
    if getattr(key, "owner_ids", None) is not None:
        clauses.append(column.in_(key.owner_ids))
    if getattr(key, "client_ids", None) is not None:
        clauses.append(column.in_(select(Owners.__table__.c.id).where(Owners.__table__.c.client_id.in_(key.client_ids))))
    return and_(*clauses) if clauses else None


def _client_predicate(column):
    from Web.models import Owners
    key = current_key()
    clauses = []
    if getattr(key, "client_ids", None) is not None:
        clauses.append(column.in_(key.client_ids))
    if getattr(key, "owner_ids", None) is not None:
        clauses.append(column.in_(select(Owners.__table__.c.client_id).where(Owners.__table__.c.id.in_(key.owner_ids))))
    return and_(*clauses) if clauses else None


def scope_predicate(model):
    from Web import models as m
    if not is_data_scoped():
        return None
    if model is m.Containers:
        # Containers can mix owners, and their packing/ship-plan payloads are
        # not tenant-scoped. Inventory may expose container_id, not the entire
        # nested physical-container resource denied to this credential.
        return false()
    if model is m.Owners:
        return _owner_predicate(model.id)
    if model is m.Clients:
        return _client_predicate(model.id)
    if model is m.WarehouseEvent:
        clauses = []
        key = current_key()
        if key.client_ids is not None:
            clauses.append(model.client_id.in_(key.client_ids))
        if key.owner_ids is not None:
            clauses.append(model.owner_id.in_(key.owner_ids))
        # Movement payloads contain both source and destination stock. A
        # destination owner alone cannot authorize disclosure of the source.
        # Check the immutable ledger too, including events recorded before the
        # trigger learned to suppress cross-owner identities. Missing history
        # fails closed for restricted keys.
        from sqlalchemy import cast, Text
        visible_transactions = db.session.query(cast(m.InventoryTransactionLog.id, Text)).filter(
            scope_predicate(m.InventoryTransactionLog)
        )
        clauses.append(or_(model.resource != "inventory-transactions",
                           model.resource_id.in_(visible_transactions)))
        return and_(*clauses)
    if model is m.InventoryTransactionLog:
        old_owner = model.old_row["owner_id"].astext
        new_owner = model.new_row["owner_id"].astext
        from sqlalchemy import cast, Text
        return and_(
            or_(old_owner.isnot(None), new_owner.isnot(None)),
            or_(model.old_row.is_(None), cast(model.old_row, Text) == "null", _owner_predicate(old_owner)),
            or_(model.new_row.is_(None), cast(model.new_row, Text) == "null", _owner_predicate(new_owner)),
        )
    if hasattr(model, "owner_id"):
        return _owner_predicate(model.owner_id)
    if model is m.InboundOrderLines:
        return model.inbound_order_id.in_(select(m.InboundOrders.__table__.c.id).where(_owner_predicate(m.InboundOrders.__table__.c.owner_id)))
    if model is m.Orders:
        predicate = _client_predicate(model.client_id)
        if current_key().owner_ids is not None:
            # A header is visible only if every line belongs to this scope.
            lines = m.Orderlines.__table__
            outside_scope = select(1).select_from(lines).where(
                lines.c.order_id == model.id,
                or_(lines.c.owner_id.is_(None), ~_owner_predicate(lines.c.owner_id)),
            ).correlate_except(lines).exists()
            predicate = and_(predicate, ~outside_scope)
        return predicate
    if hasattr(model, "client_id"):
        return _client_predicate(model.client_id)
    if hasattr(model, "product_id"):
        return model.product_id.in_(select(m.Products.__table__.c.id).where(_client_predicate(m.Products.__table__.c.client_id)))
    return false()


def scope_query(query, model):
    predicate = scope_predicate(model)
    return query.filter(predicate) if predicate is not None else query


def enforce_data_scope(*, client_id=None, owner_id=None):
    if not is_data_scoped():
        return
    from Web.models import Owners
    if owner_id is not None:
        if scope_query(db.session.query(Owners), Owners).filter_by(id=owner_id).first() is None:
            abort(403, description="Owner is outside this API key's scope")
        return
    key = current_key()
    if client_id is None or (key.client_ids is not None and client_id not in key.client_ids):
        abort(403, description="Client is outside this API key's scope")
    if key.owner_ids is not None:
        abort(403, description="An owner is required for this API key")


def install_scope_loader():
    """One session listener also scopes eager/lazy loads and detail lookups."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    if event.contains(Session, "do_orm_execute", _scope_orm_read):
        return
    event.listen(Session, "do_orm_execute", _scope_orm_read)


def _scope_orm_read(state):
    if not state.is_select or not is_data_scoped():
        return
    from sqlalchemy.orm import with_loader_criteria
    from Web import models as m
    # Criteria are built anew for each request; no closure-bound cached tenant.
    for model in (m.Products, m.ProductBarcode, m.ProductUOM, m.Owners, m.Clients, m.Suppliers,
                  m.Orders, m.Orderlines, m.InboundOrders, m.InboundOrderLines,
                  m.Inventory, m.InventoryLots, m.Containers, m.Receipts,
                  m.InventoryTransactionLog, m.WarehouseEvent):
        predicate = scope_predicate(model)
        if predicate is not None:
            state.statement = state.statement.options(with_loader_criteria(model, predicate, include_aliases=True))
