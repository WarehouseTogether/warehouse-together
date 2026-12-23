import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from Web.models import Role, RolesUsers, User, Pages, PagePermissions, HandsetProcessInstalls, HandsetProcessInstallRoles
from Web.services import user_management


class UserManagementServiceTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Role.__table__.create(self.engine)
        User.__table__.create(self.engine)
        RolesUsers.__table__.create(self.engine)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS engine")
            for model in (Pages, PagePermissions, HandsetProcessInstalls, HandsetProcessInstallRoles):
                model.__table__.create(connection)
        self.session = sessionmaker(bind=self.engine)()
        # Built-in groups are provisioned by setup, not the custom-group service.
        self.admin_role = Role(name="admin", description="Administrators")
        self.session.add(self.admin_role)
        self.session.commit()
        self.worker_role = user_management.create_role(
            self.session,
            name="worker",
        )

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    @patch(
        "Web.services.user_management.hash_password",
        return_value="hashed-password",
    )
    def test_create_user_applies_shared_defaults_and_normalization(self, hash_password):
        user = user_management.create_user(
            self.session,
            email="  USER@Example.com ",
            username="  warehouse-user ",
            password="password123",
            role_ids=[self.worker_role.id],
        )

        self.assertEqual(user.email, "user@example.com")
        self.assertEqual(user.username, "warehouse-user")
        self.assertTrue(user.active)
        self.assertFalse(user.force_password_change)
        self.assertEqual(user.password, "hashed-password")
        self.assertEqual({role.id for role in user.roles}, {self.worker_role.id})
        hash_password.assert_called_once_with("password123")

    def test_create_user_requires_a_valid_role_and_password(self):
        with self.assertRaisesRegex(
            user_management.UserManagementError,
            "at least 8 characters",
        ):
            user_management.create_user(
                self.session,
                email="user@example.com",
                password="short",
                role_ids=[self.worker_role.id],
            )

        with self.assertRaisesRegex(
            user_management.UserManagementError,
            "At least one role",
        ):
            user_management.create_user(
                self.session,
                email="user@example.com",
                password="password123",
                role_ids=[],
            )

        with self.assertRaisesRegex(
            user_management.UserManagementError,
            "do not exist",
        ):
            user_management.create_user(
                self.session,
                email="user@example.com",
                password="password123",
                role_ids=[9999],
            )

    @patch(
        "Web.services.user_management.hash_password",
        return_value="hashed-password",
    )
    def test_duplicate_email_and_username_checks_are_case_insensitive(
        self,
        _hash_password,
    ):
        user_management.create_user(
            self.session,
            email="first@example.com",
            username="Picker",
            password="password123",
            role_ids=[self.worker_role.id],
        )

        with self.assertRaisesRegex(
            user_management.UserManagementConflictError,
            "email already exists",
        ):
            user_management.create_user(
                self.session,
                email="FIRST@example.com",
                username="different",
                password="password123",
                role_ids=[self.worker_role.id],
            )

        with self.assertRaisesRegex(
            user_management.UserManagementConflictError,
            "username already exists",
        ):
            user_management.create_user(
                self.session,
                email="second@example.com",
                username="picker",
                password="password123",
                role_ids=[self.worker_role.id],
            )

    @patch(
        "Web.services.user_management.hash_password",
        return_value="hashed-password",
    )
    def test_user_cannot_deactivate_or_change_own_roles(self, _hash_password):
        user = user_management.create_user(
            self.session,
            email="admin@example.com",
            password="password123",
            role_ids=[self.admin_role.id],
        )

        with self.assertRaisesRegex(
            user_management.UserManagementError,
            "deactivate your own",
        ):
            user_management.update_user(
                self.session,
                user.id,
                actor_user_id=user.id,
                active=False,
            )

        with self.assertRaisesRegex(
            user_management.UserManagementError,
            "change your own permissions",
        ):
            user_management.update_user(
                self.session,
                user.id,
                actor_user_id=user.id,
                role_ids=[self.worker_role.id],
            )

        unchanged = user_management.update_user(
            self.session,
            user.id,
            actor_user_id=user.id,
            role_ids=[self.admin_role.id],
        )
        self.assertEqual({role.id for role in unchanged.roles}, {self.admin_role.id})

    @patch(
        "Web.services.user_management.hash_password",
        return_value="new-hashed-password",
    )
    @patch(
        "Web.services.user_management.verify_password",
        return_value=True,
    )
    def test_change_own_password_verifies_and_clears_requirement(
        self,
        verify_password,
        hash_password,
    ):
        user = User(
            email="user@example.com",
            password="old-hashed-password",
            active=True,
            force_password_change=True,
            fs_uniquifier="user-1",
            roles=[self.worker_role],
        )
        self.session.add(user)
        self.session.commit()

        user_management.change_own_password(
            self.session,
            user,
            current_password="old-password",
            new_password="new-password",
        )

        verify_password.assert_called_once_with(
            "old-password",
            "old-hashed-password",
        )
        hash_password.assert_called_once_with("new-password")
        self.assertEqual(user.password, "new-hashed-password")
        self.assertFalse(user.force_password_change)

    def test_admin_and_assigned_roles_cannot_be_deleted(self):
        with self.assertRaisesRegex(
            user_management.UserManagementError,
            "Admin group cannot be deleted",
        ):
            user_management.delete_role(self.session, self.admin_role.id)

        user = User(
            email="user@example.com",
            password="hashed-password",
            active=True,
            force_password_change=False,
            fs_uniquifier="user-2",
            roles=[self.worker_role],
        )
        self.session.add(user)
        self.session.commit()

        with self.assertRaisesRegex(
            user_management.UserManagementError,
            "assigned to users",
        ):
            user_management.delete_role(self.session, self.worker_role.id)


    def test_all_builtin_groups_cannot_be_renamed_or_deleted(self):
        from Web.permissions import BUILTIN_ROLE_NAMES
        for name in BUILTIN_ROLE_NAMES:
            role = self.admin_role if name == "admin" else Role(name=name)
            self.session.add(role)
            self.session.commit()
            with self.subTest(name=name):
                with self.assertRaisesRegex(user_management.UserManagementError, "cannot be renamed"):
                    user_management.update_role(self.session, role.id, name="replacement")
                with self.assertRaisesRegex(user_management.UserManagementError, "cannot be deleted"):
                    user_management.delete_role(self.session, role.id)
                self.assertEqual(self.session.get(Role, role.id).name, name)
                user_management.update_role(self.session, role.id, name=name, description="Updated description")
                self.assertEqual(role.description, "Updated description")

    def test_reserved_names_and_display_aliases_cannot_create_or_rename_custom_groups(self):
        for name in ("Admin", " ADMIN ", "Superuser", "SUPER USER", "operative", "Stock Control", "STOCK_CONTROL", "stock-control"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(user_management.UserManagementError, "reserved"):
                    user_management.create_role(self.session, name=name)
                with self.assertRaisesRegex(user_management.UserManagementError, "reserved"):
                    user_management.update_role(self.session, self.worker_role.id, name=name)
                self.assertEqual(self.worker_role.name, "worker")

    def test_custom_groups_can_be_created_renamed_and_deleted_with_lowercase_names(self):
        custom = user_management.create_role(self.session, name="  Night Shift  ")
        self.assertEqual(custom.name, "night shift")
        self.assertEqual(custom.display_name, "night shift")
        user_management.update_role(self.session, custom.id, name="  Dispatch Leads  ")
        self.assertEqual(custom.name, "dispatch leads")
        role_id = custom.id
        user_management.delete_role(self.session, role_id)
        self.assertIsNone(self.session.get(Role, role_id))


if __name__ == "__main__":
    unittest.main()
