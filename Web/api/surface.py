"""Single classification for published, administrative and UI API contracts."""

from copy import deepcopy

SURFACE_TAGS = {
    "public": frozenset({
        "locations", "client_owner", "containers", "counts", "equipment", "tasks", "waves",
        "products", "boms", "work_orders", "inbound_orders", "inbound_shipments",
        "receiving_slots", "receipts", "reason_codes", "replenishments", "allocations", "inventory",
        "inspections", "journeys", "orders", "outbound_shipments", "printing_api", "move",
        "directed_move", "lookups", "integration_events", "serials",
    }),
    "internal": frozenset({"handset", "session", "labour", "logs", "global_search"}),
    "admin": frozenset({"search_sources_engine", "lookup_sources_engine", "directed_move_engine",
                         "allocation_search_engine", "allocation_templates_engine", "lifecycle", "sequences", "users"}),
}

def classify_operation(path, tags):
    if path == "/api/move/merge-inventory":
        return "admin"
    if path in {"/api/inspections/configuration", "/api/inspections/stock"} or path.startswith("/api/inspections/receipt/"):
        return "internal"
    if path.startswith("/wave_management/") or path.startswith("/api/printing/"):
        return "internal"
    for surface, known_tags in SURFACE_TAGS.items():
        if known_tags.intersection(tags):
            return surface
    raise ValueError(f"API operation has no interface classification: {path} ({tags})")


def partition_spec(raw, *, public):
    spec = deepcopy(raw)
    spec.setdefault("info", {})["title"] = "Warehouse Together API (WMS)" if public else "Warehouse Together API (Engine)"
    paths = {}
    used_tags = set()
    for path, operations in spec.get("paths", {}).items():
        selected = {}
        for method, operation in operations.items():
            if method not in {"get", "post", "put", "patch", "delete", "head", "options", "trace"}:
                continue
            surface = classify_operation(path, operation.get("tags", []))
            if (surface == "public") != public:
                continue
            operation["x-interface"] = surface
            selected[method] = operation
            used_tags.update(operation.get("tags", []))
        if selected:
            for name in ("parameters", "$ref", "summary", "description"):
                if name in operations:
                    selected[name] = operations[name]
            paths[path] = selected
    spec["paths"] = paths
    spec["tags"] = [tag for tag in spec.get("tags", []) if tag.get("name") in used_tags]
    return spec
