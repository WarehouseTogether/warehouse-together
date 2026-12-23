import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy.exc import IntegrityError


WEB_ROOT = Path(__file__).resolve().parents[2] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.page_system.routes.forms.routes import _classify_submit_error  # noqa: E402


class FormSubmitErrorClassificationTest(unittest.TestCase):
    def test_postgres_raise_exception_is_action_validation_error(self):
        class PgRaiseException:
            pgcode = "P0001"

            def __str__(self):
                return "Quantity exceeds remaining PO line quantity\nCONTEXT: PL/pgSQL function"

        class WrappedException(Exception):
            orig = PgRaiseException()

        status_code, payload, log_level, internal_detail = _classify_submit_error(
            WrappedException(),
            form_structure=[],
        )

        self.assertEqual(status_code, 400)
        self.assertEqual(log_level, "warning")
        self.assertEqual(payload["code"], "action_validation_failed")
        self.assertEqual(payload["error"], "Quantity exceeds remaining PO line quantity")
        self.assertIn("CONTEXT", internal_detail)

    def test_service_validation_error_is_operator_facing(self):
        status_code, payload, log_level, internal_detail = _classify_submit_error(
            ValueError("Destination location is locked for inbound movement"),
            form_structure=[],
        )

        self.assertEqual(status_code, 400)
        self.assertEqual(log_level, "warning")
        self.assertEqual(payload["code"], "action_validation_failed")
        self.assertEqual(payload["error"], "Destination location is locked for inbound movement")
        self.assertEqual(internal_detail, "Destination location is locked for inbound movement")

    def _violation(self, pgcode, comment, message="violates constraint shifts_no_overlap"):
        orig = type("Violation", (Exception,), {})(message)
        orig.pgcode = pgcode
        orig.diag = SimpleNamespace(schema_name="wms", table_name="labour_shifts", constraint_name="shifts_no_overlap")
        with patch("Web.page_system.routes.forms.routes.db") as db:
            execute = db.engine.connect.return_value.__enter__.return_value.execute
            execute.return_value.scalar.return_value = comment
            status, payload, _, _ = _classify_submit_error(IntegrityError("UPDATE", {}, orig), [])
        return status, payload["error"], execute

    def test_check_and_exclusion_violations_use_the_constraint_comment(self):
        for pgcode in ("23514", "23P01"):
            status, error, execute = self._violation(pgcode, "This person already has a shift then.")
            self.assertEqual((status, error), (400, "This person already has a shift then."))
            self.assertEqual(
                execute.call_args.args[1],
                {"schema": "wms", "table": "labour_shifts", "constraint": "shifts_no_overlap"},
            )

    def test_constraint_without_a_comment_and_other_violations_are_unchanged(self):
        self.assertIn("violates a database constraint", self._violation("23514", None)[1])
        _, error, execute = self._violation("23505", "Not used", "duplicate key")
        self.assertEqual(error, "A record with the same value already exists.")
        execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
