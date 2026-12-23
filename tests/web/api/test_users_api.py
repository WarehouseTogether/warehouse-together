import sys
import unittest
from pathlib import Path

from marshmallow import ValidationError


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.api.users import UserCreateSchema


class UserCreateSchemaTest(unittest.TestCase):
    def test_new_user_requires_a_password(self):
        with self.assertRaises(ValidationError) as raised:
            UserCreateSchema().load({"email": "user@example.com", "role_ids": [1]})

        self.assertIn("password", raised.exception.messages)

    def test_new_user_requires_at_least_one_role(self):
        with self.assertRaises(ValidationError) as raised:
            UserCreateSchema().load(
                {"email": "user@example.com", "password": "password123", "role_ids": []}
            )

        self.assertIn("role_ids", raised.exception.messages)

    def test_new_user_is_active_by_default(self):
        data = UserCreateSchema().load(
            {"email": "user@example.com", "password": "password123", "role_ids": [1]}
        )

        self.assertTrue(data["active"])
        self.assertFalse(data["force_password_change"])

    def test_new_user_can_be_required_to_change_password(self):
        data = UserCreateSchema().load(
            {
                "email": "user@example.com",
                "password": "password123",
                "role_ids": [1],
                "force_password_change": True,
            }
        )

        self.assertTrue(data["force_password_change"])


if __name__ == "__main__":
    unittest.main()
