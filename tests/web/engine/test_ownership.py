import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.engine.inventory.service import _resolve_requested_owner_id
from Web.engine.ownership import (
    ensure_owner_belongs_to_client,
    ensure_product_belongs_to_client,
    ensure_product_owner_alignment,
)


class OwnershipHelpersTest(unittest.TestCase):
    def test_product_client_validation_accepts_matching_client(self):
        product = SimpleNamespace(id="PROD-1", client_id="CLIENT-1")
        ensure_product_belongs_to_client(product, "CLIENT-1")

    def test_product_client_validation_rejects_mismatched_client(self):
        product = SimpleNamespace(id="PROD-1", client_id="CLIENT-1")
        with self.assertRaisesRegex(ValueError, "belongs to client CLIENT-1"):
            ensure_product_belongs_to_client(product, "CLIENT-2")

    def test_owner_client_validation_rejects_mismatched_client(self):
        owner = SimpleNamespace(id="OWNER-1", client_id="CLIENT-1")
        with self.assertRaisesRegex(ValueError, "belongs to client CLIENT-1"):
            ensure_owner_belongs_to_client(owner, "CLIENT-2")

    def test_product_owner_alignment_uses_owner_client(self):
        product = SimpleNamespace(id="PROD-1", client_id="CLIENT-1")
        owner = SimpleNamespace(id="OWNER-1", client_id="CLIENT-1")
        ensure_product_owner_alignment(product, owner)

    def test_resolve_requested_owner_requires_explicit_owner_when_ambiguous(self):
        rows = [
            SimpleNamespace(owner_id="OWNER-1"),
            SimpleNamespace(owner_id="OWNER-2"),
        ]
        with self.assertRaisesRegex(ValueError, "owner_id is required"):
            _resolve_requested_owner_id(rows, None)

    def test_resolve_requested_owner_accepts_single_owner_without_prompt(self):
        rows = [
            SimpleNamespace(owner_id="OWNER-1"),
            SimpleNamespace(owner_id="OWNER-1"),
        ]
        self.assertEqual(_resolve_requested_owner_id(rows, None), "OWNER-1")


if __name__ == "__main__":
    unittest.main()
