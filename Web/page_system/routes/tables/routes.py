"""
Configurable table page routes.

Provides the datatables JSON API used by the React frontend:
- GET/POST /pages/<page>/table/datatables/json/ - DataTables JSON data
- GET /pages/<page>/table/export - the same rows as an Excel or CSV file
"""

from io import BytesIO

from flask import Blueprint, jsonify, request, current_app, abort, send_file
from flask_security import auth_required
from werkzeug.exceptions import HTTPException
from Web.database import db
from Web.error_text import viewer_is_admin
from Web.models import Pages, PageVersions
from Web.page_system.access import user_has_access_to_page
from .renderer import OperationSourceError, TableRenderer

tables_bp = Blueprint('tables', __name__)


@tables_bp.route('/pages/<page>/table/datatables/json/', methods=['GET', 'POST'])
@tables_bp.route('/pages/<page>/<element>/datatables/json/', methods=['GET', 'POST'])
@auth_required()
def datatables_json(page=None, element=None):
    """Handle DataTables JSON requests for table pages.

    Used by React frontend (api.ts:167) for fetching paginated table data.
    """
    try:
        page_object = db.session.query(Pages).filter_by(name=page).first()
        if not page_object:
            current_app.logger.error(f"Page '{page}' not found")
            abort(404, description=f"Page '{page}' not found")
        if not bool(page_object.active):
            abort(404, description=f"Page '{page}' not found")
        try:
            if not user_has_access_to_page(page_object):
                abort(403, description="Permission denied")
        except HTTPException:
            raise
        except Exception:
            current_app.logger.exception("Error during page permission check for table '%s'", page)
            return jsonify({"error": "Internal server error"}), 500

        pageversion = db.session.query(PageVersions).filter_by(
            page_id=page_object.id,
            live_version=True
        ).first()
        if not pageversion:
            current_app.logger.error(f"No live version found for page '{page}'")
            abort(404, description=f"No live version found for page '{page}'")

        content = pageversion.data
        if isinstance(content, str):
            import json
            content = json.loads(content)

        if page_object.type != 'Table':
            current_app.logger.error(f"Page '{page}' is not a table page (type: {page_object.type})")
            abort(400, description=f"Page '{page}' is not a table page")

        table_renderer = TableRenderer(content, page_object, pageversion)
        result = table_renderer.handle_json(request)

        return jsonify(result)

    except HTTPException:
        raise
    except OperationSourceError as e:
        # An operation row source rejected its parameters: show its message.
        return jsonify({"error": str(e) or "Invalid request"}), 400
    except Exception as e:
        current_app.logger.error(f"Error handling datatables JSON for page '{page}': {e}", exc_info=True)
        payload = {"error": "Error processing datatables request"}
        if viewer_is_admin():
            payload["details"] = str(e)
        return jsonify(payload), 500


@tables_bp.route('/pages/<page>/table/export/layouts', methods=['GET'])
@auth_required()
def table_export_layouts(page):
    """The export layouts set up for a table page."""
    from Web.data_exchange.exports import layouts_for
    from Web.page_system.access import check_page_access

    _data, error = check_page_access(page)
    if error:
        return error
    return jsonify({"data": [{"id": layout.id, "name": layout.name, "file_format": layout.file_format}
                             for layout in layouts_for(page)]})


@tables_bp.route('/pages/<page>/table/export', methods=['GET'])
@auth_required()
def table_export(page):
    """Download a table page's rows, with the filters, search and sorting on screen.

    Takes the arguments of the JSON request above, plus ``format`` (xlsx or
    csv) and ``columns`` (the ones shown, in order), or ``layout``.
    """
    from Web.data_exchange.exports import export_table, layouts_for
    from Web.data_exchange.files import CONTENT_TYPES
    from Web.page_system.access import check_page_access

    data, error = check_page_access(page)
    if error:
        return error
    if data["page"].type != 'Table':
        return jsonify({"error": "Only table pages can be downloaded"}), 400
    try:
        layout = None
        if request.args.get('layout'):
            layout = next((item for item in layouts_for(page) if str(item.id) == request.args['layout']), None)
            if layout is None:
                raise ValueError("That layout is not set up for this page")
        name, content, file_format = export_table(
            TableRenderer(data["config"], data["page"], data["version"]), data["page"], data["config"], request.args,
            file_format=request.args.get('format', 'xlsx'), layout=layout,
            shown=[item for item in request.args.get('columns', '').split(',') if item],
        )
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception:
        current_app.logger.exception("Error downloading table page '%s'", page)
        return jsonify({"error": "The file could not be made"}), 500
    return send_file(BytesIO(content), mimetype=CONTENT_TYPES[file_format], as_attachment=True, download_name=name)
