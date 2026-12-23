from flask import Blueprint

# Define the blueprint for the scheduler UI.
scheduler_bp = Blueprint(
    'scheduler', 
    __name__,
    url_prefix='/scheduler'
)

# Import the routes to register them with the blueprint
# This must be after scheduler_bp is defined to avoid circular imports.
from . import ui # noqa: E402,F401 