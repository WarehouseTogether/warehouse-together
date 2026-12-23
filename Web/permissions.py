"""The five built-in groups and their internal operational capabilities.

Capabilities retain the established operation names so custom integrations and
legacy assignments continue to work during upgrades. They are not extra groups
to create or assign to users.
"""

from typing import Iterable


BUILTIN_ROLES = {
    "admin": {
        "label": "Admin",
        "description": "Full access, including users, permissions and system administration.",
    },
    "superuser": {
        "label": "Superuser",
        "description": "Manage warehouse operations, stock control and warehouse setup.",
    },
    "shift_manager": {
        "label": "Shift Manager",
        "description": "Run the shift: orders, waves, staff planning, stock control and daily warehouse work.",
    },
    "operative": {
        "label": "Operative",
        "description": "Receive, put away, replenish, pick, pack and ship warehouse stock.",
    },
    "stock_control": {
        "label": "Stock Control",
        "description": "Daily warehouse work plus stock counts, adjustments, locks and quality control.",
    },
}
BUILTIN_ROLE_NAMES = frozenset(BUILTIN_ROLES)

# These core pages can change user access or author SQL. A custom page-role
# grant must not circumvent the Admin-only boundary of their matching APIs.
ADMIN_ONLY_PAGES = frozenset(
    {
        "users",
        "user_groups",
        "frm_create_user_group",
        "frm_set_user_homepage",
        "users_in_groups_list",
        "add_user_to_group",
        "view_wave_profiles",
        "wave_profile_new",
        "wave_profile_edit",
    }
)
# Catalog pages that replace the hand-built admin screens are all named admin_*.
ADMIN_ONLY_PAGE_PREFIX = "admin_"


def is_admin_only_page(page_name: object) -> bool:
    """Pages that only the admin role may open, whatever roles they are given."""
    name = str(page_name or "")
    return name in ADMIN_ONLY_PAGES or name.startswith(ADMIN_ONLY_PAGE_PREFIX)

OPERATIVE_CAPABILITIES = frozenset({"receiver", "picker", "packer", "replenisher", "shipper"})
ROLE_CAPABILITIES = {
    "operative": OPERATIVE_CAPABILITIES,
    "stock_control": OPERATIVE_CAPABILITIES | {"inventory_controller"},
    "shift_manager": OPERATIVE_CAPABILITIES | {"inventory_controller", "supervisor"},
    "superuser": OPERATIVE_CAPABILITIES | {"inventory_controller", "supervisor", "configurator"},
}

# Exact old built-in names only: unrelated custom groups are never guessed.
LEGACY_ROLE_MAPPING = {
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


def effective_role_names(role_names: Iterable[str]) -> set[str]:
    """Expand assigned built-in groups without treating capabilities as roles."""
    names = set(role_names)
    for name in tuple(names):
        names.update(ROLE_CAPABILITIES.get(name, ()))
    return names


def role_display_name(name: str) -> str:
    return BUILTIN_ROLES.get(name, {}).get("label", name)


def ensure_builtin_roles(datastore):
    """Seed exactly the five defaults using the existing security datastore."""
    return {
        name: datastore.find_or_create_role(name=name, description=definition["description"])
        for name, definition in BUILTIN_ROLES.items()
    }
