"""Configurable wave/order lifecycle service.

The lifecycle service derives ``waves.status`` and ``orders.status`` from the
real operational state (allocations, allocation queue, task headers/details,
outbound shipment lines, ``orderlines.is_shipped``) plus a small number of
explicit flags (``waves.released_at``, ``waves.cancelled_at``,
``orders.cancelled_at``, and ``waves.clustering_requested_at``).

The mapping from state to status is stored as a single JSON document in
``engine.global_settings`` under the key ``lifecycle_config`` and can be edited
at runtime through the admin UI / lifecycle API. A built-in default is shipped
with the application so new installs work out of the box.

Public API:

    from Web.engine.lifecycle import (
        recompute_wave_status,
        recompute_order_status,
        recompute_for_orderlines,
        recompute_for_allocations,
        recompute_for_tasks,
        recompute_for_shipment_lines,
        update_wave_header,
        mark_wave_released,
        mark_wave_cancelled,
        mark_order_cancelled,
        diagnose_wave,
        diagnose_order,
        get_lifecycle_config,
        set_lifecycle_config,
        reset_lifecycle_config,
        DEFAULT_LIFECYCLE_CONFIG,
    )

Hook points should call the recompute helpers *before* their own
``db.session.commit()`` so the derived status rides along on the same
transaction that produced the new state.
"""

from .config import (
    DEFAULT_LIFECYCLE_CONFIG,
    LIFECYCLE_CONFIG_KEY,
    get_lifecycle_config,
    is_using_default_config,
    reset_lifecycle_config,
    set_lifecycle_config,
    validate_lifecycle_config,
)
from .service import (
    diagnose_order,
    diagnose_wave,
    mark_order_cancelled,
    mark_wave_cancelled,
    mark_wave_released,
    recompute_all,
    recompute_for_allocations,
    recompute_for_orderlines,
    recompute_for_orders,
    recompute_for_shipment_lines,
    recompute_for_tasks,
    recompute_for_waves,
    recompute_order_status,
    recompute_wave_status,
    release_wave_tasks,
    update_wave_header,
)

__all__ = [
    "DEFAULT_LIFECYCLE_CONFIG",
    "LIFECYCLE_CONFIG_KEY",
    "diagnose_order",
    "diagnose_wave",
    "get_lifecycle_config",
    "is_using_default_config",
    "mark_order_cancelled",
    "mark_wave_cancelled",
    "mark_wave_released",
    "recompute_all",
    "recompute_for_allocations",
    "recompute_for_orderlines",
    "recompute_for_orders",
    "recompute_for_shipment_lines",
    "recompute_for_tasks",
    "recompute_for_waves",
    "recompute_order_status",
    "recompute_wave_status",
    "release_wave_tasks",
    "reset_lifecycle_config",
    "set_lifecycle_config",
    "update_wave_header",
    "validate_lifecycle_config",
]
