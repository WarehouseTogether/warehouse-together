from types import SimpleNamespace

from Web.page_system.access import user_has_access_to_page
from Web.permissions import is_admin_only_page


def _user(*roles):
    role_objects = [SimpleNamespace(id=index, name=name) for index, name in enumerate(roles, start=1)]
    return SimpleNamespace(
        is_authenticated=True,
        active=True,
        roles=role_objects,
        has_role=lambda name: name in roles,
    )


def test_admin_pages_are_admin_only_by_prefix_or_list():
    assert is_admin_only_page("admin_users")
    assert is_admin_only_page("users")
    assert not is_admin_only_page("items")
    assert not is_admin_only_page(None)


def test_a_group_granted_an_admin_page_still_cannot_open_it():
    user = _user("superuser")
    granted = SimpleNamespace(name="admin_setting_edit", roles=user.roles)
    assert user_has_access_to_page(granted, user) is False
    assert user_has_access_to_page(SimpleNamespace(name="items", roles=user.roles), user) is True
    assert user_has_access_to_page(granted, _user("admin")) is True
