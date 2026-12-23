from __future__ import annotations

from typing import Optional

from Web.database import db
from Web.models import Clients, Inventory, Owners


def _normalize_identifier(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def resolve_client(*, client_id: Optional[str] = None, session=None) -> Clients:
    session = session or db.session
    normalized_client_id = _normalize_identifier(client_id)

    if normalized_client_id:
        client = session.query(Clients).filter(Clients.id == normalized_client_id).first()
        if client is None:
            raise ValueError(f"Client {normalized_client_id} not found")
        if not bool(client.active):
            raise ValueError(f"Client {normalized_client_id} is inactive")
        return client

    active_clients = (
        session.query(Clients)
        .filter(Clients.active == True)
        .order_by(Clients.id.asc())
        .all()
    )
    if not active_clients:
        raise ValueError("No active clients configured")
    if len(active_clients) > 1:
        raise ValueError("Multiple active clients exist; client_id is required")
    return active_clients[0]


def resolve_owner(
    *,
    client_id: str,
    owner_id: Optional[str] = None,
    session=None,
) -> Owners:
    session = session or db.session
    normalized_client_id = _normalize_identifier(client_id)
    if normalized_client_id is None:
        raise ValueError("client_id is required to resolve an owner")

    normalized_owner_id = _normalize_identifier(owner_id)
    if normalized_owner_id:
        owner = session.query(Owners).filter(Owners.id == normalized_owner_id).first()
        if owner is None:
            raise ValueError(f"Owner {normalized_owner_id} not found")
        if not bool(owner.active):
            raise ValueError(f"Owner {normalized_owner_id} is inactive")
        if str(owner.client_id) != str(normalized_client_id):
            raise ValueError(f"Owner {normalized_owner_id} does not belong to client {normalized_client_id}")
        return owner

    active_owners = (
        session.query(Owners)
        .filter(
            Owners.client_id == normalized_client_id,
            Owners.active == True,
        )
        .order_by(Owners.id.asc())
        .all()
    )
    if not active_owners:
        raise ValueError(f"No active owners configured for client {normalized_client_id}")
    if len(active_owners) > 1:
        raise ValueError(f"Multiple active owners exist for client {normalized_client_id}; owner_id is required")
    return active_owners[0]


def ensure_product_belongs_to_client(product, client_id: str) -> None:
    product_client_id = _normalize_identifier(getattr(product, "client_id", None))
    normalized_client_id = _normalize_identifier(client_id)
    if product_client_id is None:
        raise ValueError(f"Product {getattr(product, 'id', None)} does not have a client_id")
    if product_client_id != normalized_client_id:
        raise ValueError(
            f"Product {getattr(product, 'id', None)} belongs to client {product_client_id}, "
            f"not {normalized_client_id}"
        )


def ensure_owner_belongs_to_client(owner, client_id: str) -> None:
    owner_client_id = _normalize_identifier(getattr(owner, "client_id", None))
    normalized_client_id = _normalize_identifier(client_id)
    if owner_client_id is None:
        raise ValueError(f"Owner {getattr(owner, 'id', None)} does not have a client_id")
    if owner_client_id != normalized_client_id:
        raise ValueError(
            f"Owner {getattr(owner, 'id', None)} belongs to client {owner_client_id}, "
            f"not {normalized_client_id}"
        )


def resolve_product_scope(
    product,
    *,
    owner_id: Optional[str] = None,
    session=None,
):
    client = resolve_client(client_id=getattr(product, "client_id", None), session=session)
    ensure_product_belongs_to_client(product, client.id)
    owner = resolve_owner(client_id=client.id, owner_id=owner_id, session=session)
    ensure_owner_belongs_to_client(owner, client.id)
    return client, owner


def ensure_product_owner_alignment(product, owner) -> None:
    ensure_product_belongs_to_client(product, owner.client_id)


def ensure_single_owner_per_product_in_location(
    *,
    location_id: str,
    product_id: str,
    owner_id: str,
    container_id: Optional[str] = None,
    exclude_inventory_ids: Optional[list[int]] = None,
    session=None,
) -> None:
    session = session or db.session
    query = session.query(Inventory).filter(
        Inventory.location_id == location_id,
        Inventory.product_id == product_id,
        Inventory.owner_id != owner_id,
        # Zero-quantity rows are retired history, not another owner's stock.
        Inventory.quantity != 0,
    )
    if container_id is not None:
        query = query.filter(Inventory.container_id == container_id)
    if exclude_inventory_ids:
        query = query.filter(Inventory.id.notin_(exclude_inventory_ids))

    conflict = query.first()
    if conflict is not None:
        raise ValueError(
            f"Location {location_id} already contains product {product_id} for owner {conflict.owner_id}; "
            f"cannot place stock for owner {owner_id}"
        )
