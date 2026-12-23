from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from Web.page_system.access import user_has_access_to_page


class PageAccessTests(unittest.TestCase):
    def test_admin_keeps_implicit_access_without_page_role_assignment(self) -> None:
        admin = SimpleNamespace(has_role=lambda role: role == "admin", roles=[], is_authenticated=True, active=True)
        page = SimpleNamespace(roles=[])

        with patch("Web.page_system.access.current_user", admin):
            self.assertTrue(user_has_access_to_page(page))

    def test_non_admin_needs_a_page_role_intersection(self) -> None:
        receiver = SimpleNamespace(id=10)
        picker = SimpleNamespace(id=20)
        user = SimpleNamespace(has_role=lambda _role: False, roles=[receiver], is_authenticated=True, active=True)

        with patch("Web.page_system.access.current_user", user):
            self.assertTrue(user_has_access_to_page(SimpleNamespace(roles=[receiver])))
            self.assertFalse(user_has_access_to_page(SimpleNamespace(roles=[picker])))


if __name__ == "__main__":
    unittest.main()
