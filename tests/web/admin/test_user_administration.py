import unittest

from flask import Flask

from Web.admin.users.user_administration import (
    CreateUserForm,
    EditUserForm,
    user_administration,
)


class UserAdministrationRoutesTest(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SECRET_KEY="test-secret",
            TESTING=True,
            WTF_CSRF_ENABLED=False,
        )
        self.app.register_blueprint(
            user_administration,
            url_prefix="/useradmin",
        )

    def test_state_changing_shortcuts_only_accept_post(self):
        methods_by_rule = {rule.rule: rule.methods for rule in self.app.url_map.iter_rules()}

        self.assertEqual(
            methods_by_rule["/useradmin/user/enable/<int:user_id>"],
            {"OPTIONS", "POST"},
        )
        self.assertEqual(
            methods_by_rule["/useradmin/user/disable/<int:user_id>"],
            {"OPTIONS", "POST"},
        )
        self.assertEqual(
            methods_by_rule["/useradmin/delete_role/<int:role_id>"],
            {"OPTIONS", "POST"},
        )

    def test_edit_form_does_not_require_hidden_password_fields(self):
        with self.app.test_request_context(
            method="POST",
            data={
                "email": "user@example.com",
                "username": "warehouse-user",
            },
        ):
            form = EditUserForm()
            self.assertTrue(form.validate(), form.errors)

    def test_create_form_requires_password_and_role(self):
        with self.app.test_request_context(
            method="POST",
            data={
                "email": "user@example.com",
                "password": "short",
                "password_confirm": "short",
            },
        ):
            form = CreateUserForm()
            form.roles.choices = [(1, "worker")]

            self.assertFalse(form.validate())
            self.assertIn("password", form.errors)
            self.assertIn("roles", form.errors)


if __name__ == "__main__":
    unittest.main()
