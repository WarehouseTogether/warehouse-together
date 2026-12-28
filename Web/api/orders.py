from flask import g, request, jsonify
from Web.engine.integration.requests import record_request, request_actor, RequestConflict
from sqlalchemy.orm import joinedload
from sqlalchemy import or_

from flask.views import MethodView
from flask_smorest import Blueprint, abort
from .auth_utils import require_session_or_api_key, require_operational_access
from Web.models import Orders, Orderlines  # Adjust the import statement according to your project structure
from Web.database import db
from Web.api.schemas import (
    OrderWriteSchema, OrderLineWriteSchema, OrderReasonSchema,
    OrderlineSchema, 
    OrderSchema, 
    OrderPaginationParameters,
    wrap_schema_data,
    wrap_schema_list
)

from Web.engine.orders import documents as service, holds
from sqlalchemy.exc import IntegrityError


def _mutate(operation, *args, **kwargs):
    try:
        result = operation(*args, **kwargs)
        db.session.commit()
        return {'data': result}
    except LookupError as exc:
        db.session.rollback()
        abort(404, message=str(exc))
    except (service.OrderConflict, RequestConflict, IntegrityError) as exc:
        db.session.rollback()
        abort(409, message='Document conflicts with an existing record' if isinstance(exc, IntegrityError) else str(exc))
    except ValueError as exc:
        db.session.rollback()
        abort(422, message=str(exc))


blp = Blueprint(
    'orders', 'orders', url_prefix='/api/orders',
    description='Orders API'
)

# Envelopes for Swagger and AI documentation
OrderEnvelope = wrap_schema_data(OrderSchema)
OrderListEnvelope = wrap_schema_list(OrderSchema)

@blp.route('')
class OrdersView(MethodView):
    @require_operational_access("supervisor")
    @blp.arguments(OrderWriteSchema)
    @blp.response(201, OrderEnvelope)
    def post(self, data):
        """Create an order and its lines atomically using stable external IDs."""
        if request.headers.get('Idempotency-Key'):
            def create_once():
                payload, status, replayed = record_request(db.session, request_actor(), 'orders.create',
                    request.headers['Idempotency-Key'], data,
                    lambda: {'data': OrderSchema().dump(service.create_order(data))})
                response = jsonify(payload)
                response.status_code = status
                response.headers['Idempotency-Replayed'] = str(replayed).lower()
                return response
            return _mutate(create_once)['data']
        return _mutate(service.create_order, data)

    @require_session_or_api_key
    @blp.arguments(OrderPaginationParameters, location='query')
    @blp.response(200, OrderListEnvelope)
    def get(self, args):
        """List all orders with pagination"""
        page = args.get('page_number', 1)
        size = args.get('page_size', 50)
        status = args.get('status')
        client_id = args.get('client_id')
        order_type = args.get('order_type')
        reference = args.get('reference')
        product_id = args.get('product_id')
        
        query = Orders.query.options(joinedload(Orders.orderlines))
        
        if status:
            query = query.filter(Orders.status == status)
        if client_id:
            query = query.filter(Orders.client_id == client_id)
        if order_type:
            query = query.filter(Orders.order_type == order_type)
        if reference:
            query = query.filter(or_(Orders.id.ilike(f"%{reference}%"), Orders.alias.ilike(f"%{reference}%")))
        if product_id:
            query = query.filter(Orders.orderlines.any(Orderlines.product_id == product_id))
        if args.get('created_from'):
            query = query.filter(Orders.creation_date >= args['created_from'])
        if args.get('created_to'):
            query = query.filter(Orders.creation_date <= args['created_to'])

        allowed_sort_fields = {
            'creation_date': Orders.creation_date,
            '-creation_date': Orders.creation_date.desc(),
            'ship_by_date': Orders.ship_by_date,
            '-ship_by_date': Orders.ship_by_date.desc(),
            'id': Orders.id,
            '-id': Orders.id.desc(),
            'status': Orders.status,
            '-status': Orders.status.desc(),
        }
        for sort_key in str(args.get('sort') or '-creation_date').split(','):
            if sort_key.strip() in allowed_sort_fields:
                query = query.order_by(allowed_sort_fields[sort_key.strip()])
            
        total = query.count()
        paginated_orders = query.limit(size).offset((page - 1) * size).all()
        
        meta = {
            "page": {
                "number": page,
                "size": size,
                "total": total,
                "total_pages": (total + size - 1) // size
            }
        }
        # Let flask-smorest/marshmallow serialize once
        return {"data": paginated_orders, "meta": meta}
    
@blp.route('/<string:order_id>')
class OrderDetailView(MethodView):
    @require_session_or_api_key
    @blp.response(200, OrderEnvelope)
    def get(self, order_id):
        """Get order details"""
        order = db.session.query(Orders).filter_by(id=order_id).first()
        if order is None:
            abort(404, message="Order not found")
        return {"data": order}

    @require_operational_access("supervisor")
    @blp.arguments(OrderWriteSchema(partial=True))
    @blp.response(200, OrderEnvelope)
    def patch(self, data, order_id):
        """Amend an order before allocation or wave processing starts."""
        return _mutate(service.update_order, order_id, data)


@blp.route('/<string:order_id>/lines')
class OrderLinesView(MethodView):
    @require_operational_access("supervisor")
    @blp.arguments(OrderLineWriteSchema)
    @blp.response(201, wrap_schema_data(OrderlineSchema))
    def post(self, data, order_id):
        """Add a line to an order."""
        return _mutate(service.create_line, order_id, data)


@blp.route('/<string:order_id>/lines/<string:line_id>')
class OrderLineView(MethodView):
    @require_operational_access("supervisor")
    @blp.arguments(OrderLineWriteSchema(partial=True))
    @blp.response(200, wrap_schema_data(OrderlineSchema))
    def patch(self, data, order_id, line_id):
        """Change a line on an order."""
        return _mutate(service.update_line, order_id, line_id, data)

    @require_operational_access("supervisor")
    @blp.response(204)
    def delete(self, order_id, line_id):
        """Remove a line from an order."""
        _mutate(service.update_line, order_id, line_id, delete=True)


@blp.route('/<string:order_id>/cancel')
class OrderCancelView(MethodView):
    @require_operational_access("supervisor")
    @blp.arguments(OrderReasonSchema)
    @blp.response(200, OrderEnvelope)
    def post(self, data, order_id):
        """Cancel an order before its stock is picked; replaying cancellation is safe.

        Reserved stock is given back and unstarted pick work is cancelled.
        """
        return _mutate(service.cancel_order, order_id, data.get('reason'))


@blp.route('/<string:order_id>/hold')
class OrderHoldView(MethodView):
    @require_operational_access("supervisor")
    @blp.arguments(OrderReasonSchema)
    @blp.response(200)
    def post(self, data, order_id):
        """Put an order on hold: no new waves, allocation or picking, and it cannot ship."""
        actor = (getattr(g, 'audit_actor', None) or {}).get('username')
        return _mutate(holds.hold_order, order_id, data.get('reason'), actor)

    @require_operational_access("supervisor")
    @blp.response(200)
    def delete(self, order_id):
        """Take an order off hold and let its paused picking carry on."""
        return _mutate(holds.release_order, order_id)
