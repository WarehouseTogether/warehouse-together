from flask.views import MethodView
from flask_smorest import Blueprint

from .auth_utils import require_session_or_api_key
from Web.api.schemas import (
    ReceivingSlotPaginationParameters,
    ReceivingSlotSchema,
    wrap_schema_data,
    wrap_schema_list,
)
from Web.models import ReceivingSlots


blp = Blueprint(
    'receiving_slots',
    'receiving_slots',
    url_prefix='/api/receiving-slots',
    description='Receiving slots used for inbound schedule planning',
)

ReceivingSlotEnvelope = wrap_schema_data(ReceivingSlotSchema)
ReceivingSlotListEnvelope = wrap_schema_list(ReceivingSlotSchema)


@blp.route('')
class ReceivingSlotListView(MethodView):
    @require_session_or_api_key
    @blp.arguments(ReceivingSlotPaginationParameters, location='query')
    @blp.response(200, ReceivingSlotListEnvelope)
    def get(self, params):
        page = params.get('page_number', 1)
        size = params.get('page_size', 200)
        active = params.get('active')
        sort = params.get('sort') or 'sort_order'

        query = ReceivingSlots.query
        if active is not None:
            query = query.filter(ReceivingSlots.active == active)

        allowed_sort_fields = {
            'id': ReceivingSlots.id.asc(),
            '-id': ReceivingSlots.id.desc(),
            'name': ReceivingSlots.name.asc(),
            '-name': ReceivingSlots.name.desc(),
            'sort_order': ReceivingSlots.sort_order.asc(),
            '-sort_order': ReceivingSlots.sort_order.desc(),
        }
        query = query.order_by(allowed_sort_fields.get(sort, ReceivingSlots.sort_order.asc()), ReceivingSlots.name.asc())

        total = query.count()
        rows = query.limit(size).offset((page - 1) * size).all()
        return {
            'data': rows,
            'meta': {
                'page': {
                    'number': page,
                    'size': size,
                    'total': total,
                    'total_pages': (total + size - 1) // size,
                }
            },
        }
