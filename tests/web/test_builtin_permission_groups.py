from types import SimpleNamespace

from Web.permissions import BUILTIN_ROLE_NAMES, effective_role_names, ensure_builtin_roles, role_display_name
from Web.page_system.access import user_has_access_to_page


def test_groups_have_distinct_operational_boundaries():
    assert BUILTIN_ROLE_NAMES == {"admin", "superuser", "shift_manager", "operative", "stock_control"}
    operative = effective_role_names(["operative"])
    stock = effective_role_names(["stock_control"])
    shift_manager = effective_role_names(["shift_manager"])
    superuser = effective_role_names(["superuser"])
    assert {"receiver", "picker", "packer", "replenisher", "shipper"} <= operative
    assert not {"inventory_controller", "supervisor", "configurator", "admin"} & operative
    assert "inventory_controller" in stock
    assert not {"supervisor", "configurator", "admin"} & stock
    assert {"inventory_controller", "supervisor", "picker"} <= shift_manager
    assert not {"configurator", "admin", "superuser"} & shift_manager
    assert {"inventory_controller", "supervisor", "configurator"} <= superuser
    assert "admin" not in superuser
    assert effective_role_names(["cold_store"]) == {"cold_store"}


def test_first_admin_setup_creates_only_the_builtin_groups():
    calls = []
    datastore = SimpleNamespace(find_or_create_role=lambda **kwargs: calls.append(kwargs) or kwargs["name"])
    result = ensure_builtin_roles(datastore)
    assert set(result) == BUILTIN_ROLE_NAMES
    assert {entry["name"] for entry in calls} == BUILTIN_ROLE_NAMES
    assert all(entry["description"] for entry in calls)
    assert role_display_name("stock_control") == "Stock Control"
    assert role_display_name("cold_store") == "cold_store"


def test_explicit_principal_page_check_does_not_borrow_browser_privileges():
    def principal(role_id, name, active=True):
        return SimpleNamespace(
            roles=[SimpleNamespace(id=role_id)],
            active=active,
            is_authenticated=True,
            has_role=lambda requested: requested == name,
        )

    page = SimpleNamespace(roles=[SimpleNamespace(id=2)])
    assert user_has_access_to_page(page, user=principal(2, "stock_control"))
    assert not user_has_access_to_page(page, user=principal(3, "operative"))
    assert not user_has_access_to_page(page, user=principal(2, "stock_control", active=False))
    assert user_has_access_to_page(page, user=principal(1, "admin"))
    assert not user_has_access_to_page(page, user=principal(1, "admin", active=False))


def test_custom_page_grant_cannot_authorize_user_management_or_sql_authoring():
    custom = SimpleNamespace(
        roles=[SimpleNamespace(id=9)],
        active=True,
        is_authenticated=True,
        has_role=lambda _: False,
    )
    for page_name in ("add_user_to_group", "frm_create_user_group", "frm_set_user_homepage", "wave_profile_edit"):
        page = SimpleNamespace(name=page_name, roles=[SimpleNamespace(id=9)])
        assert not user_has_access_to_page(page, user=custom)
    assert user_has_access_to_page(SimpleNamespace(name="custom_cold_page", roles=[SimpleNamespace(id=9)]), user=custom)
