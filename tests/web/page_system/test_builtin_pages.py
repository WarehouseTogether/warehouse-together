"""Admin screens are pages in the Page Manager; the ones written in code use the builtin type."""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from Web.page_system.access import user_has_access_to_page
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.operations import BUILTIN_SCREENS, build_initial_page_config
from Web.page_system.rendering import menu as menu_module

REPO = Path(__file__).resolve().parents[3]
CATALOG = REPO / "Web/page_system/catalog"
FOLDERS = json.loads((CATALOG / "manifest.json").read_text())["folders"]
ADMIN_FOLDERS = [f for f in FOLDERS if f["name"] == "Admin" or f.get("parent") == "Admin"]


def test_new_builtin_page_is_valid_and_unknown_screens_are_refused():
    assert ConfigValidator.validate_config(build_initial_page_config("builtin", "New"), "builtin") == (True, [])
    for section in (None, {}, {"screen": "nope"}):
        valid, errors = ConfigValidator.validate_config({"type": "builtin", "builtin": section}, "builtin")
        assert not valid and "builtin.screen" in errors[0]


def test_every_builtin_screen_has_one_page_and_a_component():
    shown = [
        json.loads((CATALOG / page["config"]).read_text())["builtin"]["screen"]
        for folder in FOLDERS
        for page in folder["pages"]
        if page["type"] == "builtin"
    ]
    assert sorted(shown) == sorted(BUILTIN_SCREENS)
    source = (REPO / "gui/src/modules/BuiltInScreen.tsx").read_text()
    assert set(re.findall(r"^    (\w+): \(\) =>", source, re.M)) == set(BUILTIN_SCREENS)


def test_admin_folder_pages_are_admin_only():
    pages = [page for folder in ADMIN_FOLDERS for page in folder["pages"]]
    assert len(ADMIN_FOLDERS) == 5
    assert all(page["roles"] == ["admin"] and page["name"].startswith("admin_") for page in pages)


def test_builtin_pages_stay_admin_only_under_any_name():
    role = SimpleNamespace(id=1, name="superuser")
    user = SimpleNamespace(is_authenticated=True, active=True, roles=[role], has_role=lambda name: name == "superuser")
    assert user_has_access_to_page(SimpleNamespace(name="my_logs", type="builtin", roles=[role]), user) is False
    assert user_has_access_to_page(SimpleNamespace(name="my_logs", type="Table", roles=[role]), user) is True


@pytest.mark.parametrize(
    "admin, pages, expected",
    [(True, ["admin_page_manager"], []), (True, ["items"], ["#/admin/pages"]), (False, ["items"], [])],
)
def test_page_manager_link_is_kept_when_its_page_is_not_on_the_menu(monkeypatch, admin, pages, expected):
    monkeypatch.setattr(menu_module, "current_user", SimpleNamespace(has_role=lambda name: admin))
    folders = [{"pages": [{"name": name} for name in pages]}]
    assert [item["url"] for item in menu_module.menu._build_static_menu_items(folders)] == expected
