from flask.views import MethodView
from flask_smorest import Blueprint, abort
from marshmallow import fields

from Web.api.schemas import ClientSchema, OwnerSchema, SupplierSchema, PaginationParameters, wrap_schema_data, wrap_schema_list
from Web.database import db
from Web.engine.ownership import resolve_client
from Web.models import Clients, Owners, Suppliers
from .auth_utils import require_session_or_api_key, require_operational_access
from .scopes import enforce_data_scope


blp = Blueprint(
    "client_owner",
    "client_owner",
    url_prefix="/api",
    description="Client, Owner and Supplier master data API",
)


ClientEnvelope = wrap_schema_data(ClientSchema)
ClientListEnvelope = wrap_schema_list(ClientSchema)
OwnerEnvelope = wrap_schema_data(OwnerSchema)
OwnerListEnvelope = wrap_schema_list(OwnerSchema)
SupplierEnvelope = wrap_schema_data(SupplierSchema)
SupplierListEnvelope = wrap_schema_list(SupplierSchema)


class ClientPaginationParameters(PaginationParameters):
    active = fields.Boolean(data_key="filter[active]")


class OwnerPaginationParameters(PaginationParameters):
    active = fields.Boolean(data_key="filter[active]")
    client_id = fields.String(data_key="filter[client_id]")


class SupplierPaginationParameters(PaginationParameters):
    active = fields.Boolean(data_key="filter[active]")
    client_id = fields.String(data_key="filter[client_id]")


def _pagination_meta(page_number: int, page_size: int, total: int) -> dict:
    return {
        "page": {
            "number": page_number,
            "size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size,
        }
    }


@blp.route("/clients")
class ClientListView(MethodView):
    @require_session_or_api_key
    @blp.arguments(ClientPaginationParameters, location="query")
    @blp.response(200, ClientListEnvelope)
    def get(self, args):
        page_number = args.get("page_number", 1)
        page_size = args.get("page_size", 50)
        active = args.get("active")

        query = Clients.query.order_by(Clients.id.asc())
        if active is not None:
            query = query.filter(Clients.active == active)

        total = query.count()
        rows = query.limit(page_size).offset((page_number - 1) * page_size).all()
        return {"data": rows, "meta": _pagination_meta(page_number, page_size, total)}

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(ClientSchema)
    @blp.response(201, ClientEnvelope)
    def post(self, data):
        """Create a client."""
        client_id = str(data.get("id") or "").strip()
        if not client_id:
            abort(422, message="Validation failed", errors={"id": "id is required"})
        if Clients.query.get(client_id):
            abort(409, message="Conflict", errors={"id": "Client already exists"})

        client = Clients(
            id=client_id,
            name=data.get("name"),
            active=bool(data.get("active", True)),
        )
        db.session.add(client)
        db.session.commit()
        return {"data": client}, 201


@blp.route("/clients/<string:client_id>")
class ClientDetailView(MethodView):
    @require_session_or_api_key
    @blp.response(200, ClientEnvelope)
    def get(self, client_id):
        client = Clients.query.get(client_id)
        if client is None:
            abort(404, message="Client not found")
        return {"data": client}

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(ClientSchema(partial=True))
    @blp.response(200, ClientEnvelope)
    def patch(self, data, client_id):
        """Change a client's name, or make it active or inactive."""
        client = Clients.query.get(client_id)
        if client is None:
            abort(404, message="Client not found")
        if "id" in data:
            abort(422, message="Changing the client id is not allowed")

        if "name" in data:
            client.name = data["name"]
        if "active" in data:
            client.active = bool(data["active"])

        db.session.commit()
        return {"data": client}


@blp.route("/owners")
class OwnerListView(MethodView):
    @require_session_or_api_key
    @blp.arguments(OwnerPaginationParameters, location="query")
    @blp.response(200, OwnerListEnvelope)
    def get(self, args):
        page_number = args.get("page_number", 1)
        page_size = args.get("page_size", 50)
        active = args.get("active")
        client_id = args.get("client_id")

        query = Owners.query.order_by(Owners.client_id.asc(), Owners.id.asc())
        if active is not None:
            query = query.filter(Owners.active == active)
        if client_id:
            query = query.filter(Owners.client_id == client_id)

        total = query.count()
        rows = query.limit(page_size).offset((page_number - 1) * page_size).all()
        return {"data": rows, "meta": _pagination_meta(page_number, page_size, total)}

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(OwnerSchema)
    @blp.response(201, OwnerEnvelope)
    def post(self, data):
        """Create an owner for a client's stock."""
        owner_id = str(data.get("id") or "").strip()
        if not owner_id:
            abort(422, message="Validation failed", errors={"id": "id is required"})
        if Owners.query.get(owner_id):
            abort(409, message="Conflict", errors={"id": "Owner already exists"})

        try:
            client = resolve_client(client_id=data.get("client_id"))
        except ValueError as exc:
            abort(422, message="Validation failed", errors={"client_id": str(exc)})

        owner = Owners(
            id=owner_id,
            client_id=client.id,
            name=data.get("name"),
            active=bool(data.get("active", True)),
        )
        db.session.add(owner)
        db.session.commit()
        return {"data": owner}, 201


@blp.route("/owners/<string:owner_id>")
class OwnerDetailView(MethodView):
    @require_session_or_api_key
    @blp.response(200, OwnerEnvelope)
    def get(self, owner_id):
        owner = Owners.query.get(owner_id)
        if owner is None:
            abort(404, message="Owner not found")
        return {"data": owner}

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(OwnerSchema(partial=True))
    @blp.response(200, OwnerEnvelope)
    def patch(self, data, owner_id):
        """Change an owner's name, or make it active or inactive."""
        owner = Owners.query.get(owner_id)
        if owner is None:
            abort(404, message="Owner not found")
        if "id" in data:
            abort(422, message="Changing the owner id is not allowed")
        if "client_id" in data and str(data["client_id"]) != str(owner.client_id):
            abort(422, message="Changing the owner client_id is not allowed")

        if "name" in data:
            owner.name = data["name"]
        if "active" in data:
            owner.active = bool(data["active"])

        db.session.commit()
        return {"data": owner}


def create_supplier(data):
    supplier_id = str(data.get("id") or "").strip()
    if not supplier_id:
        abort(422, message="Validation failed", errors={"id": "id is required"})
    try:
        client = resolve_client(client_id=data.get("client_id"))
    except ValueError as exc:
        abort(422, message="Validation failed", errors={"client_id": str(exc)})
    enforce_data_scope(client_id=client.id)
    if db.session.get(Suppliers, (client.id, supplier_id)):
        abort(409, message="Conflict", errors={"id": "Supplier already exists for this client"})

    supplier = Suppliers(
        client_id=client.id,
        id=supplier_id,
        name=data.get("name"),
        active=bool(data.get("active", True)),
    )
    db.session.add(supplier)
    db.session.commit()
    return {"data": supplier}, 201


def update_supplier(data, client_id, supplier_id):
    supplier = _supplier_or_404(client_id, supplier_id)
    if "id" in data and str(data["id"]) != supplier.id:
        abort(422, message="Changing the supplier id is not allowed")
    if "client_id" in data and str(data["client_id"]) != str(supplier.client_id):
        abort(422, message="Changing the supplier client_id is not allowed")

    if "name" in data:
        supplier.name = data["name"]
    if "active" in data:
        supplier.active = bool(data["active"])

    db.session.commit()
    return {"data": supplier}


@blp.route("/suppliers")
class SupplierListView(MethodView):
    @require_session_or_api_key
    @blp.arguments(SupplierPaginationParameters, location="query")
    @blp.response(200, SupplierListEnvelope)
    def get(self, args):
        page_number = args.get("page_number", 1)
        page_size = args.get("page_size", 50)
        active = args.get("active")
        client_id = args.get("client_id")

        query = Suppliers.query.order_by(Suppliers.client_id.asc(), Suppliers.id.asc())
        if active is not None:
            query = query.filter(Suppliers.active == active)
        if client_id:
            query = query.filter(Suppliers.client_id == client_id)

        total = query.count()
        rows = query.limit(page_size).offset((page_number - 1) * page_size).all()
        return {"data": rows, "meta": _pagination_meta(page_number, page_size, total)}

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(SupplierSchema)
    @blp.response(201, SupplierEnvelope)
    def post(self, data):
        """Create a supplier for a client."""
        return create_supplier(data)

def _supplier_or_404(client_id, supplier_id):
    supplier = Suppliers.query.filter_by(client_id=client_id, id=supplier_id).first()
    if supplier is None:
        abort(404, message="Supplier not found")
    return supplier


@blp.route("/clients/<string:client_id>/suppliers/<string:supplier_id>")
class SupplierDetailView(MethodView):
    @require_session_or_api_key
    @blp.response(200, SupplierEnvelope)
    def get(self, client_id, supplier_id):
        return {"data": _supplier_or_404(client_id, supplier_id)}

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(SupplierSchema(partial=True))
    @blp.response(200, SupplierEnvelope)
    def patch(self, data, client_id, supplier_id):
        """Change a supplier."""
        return update_supplier(data, client_id, supplier_id)
