import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from Web.engine.inventory import service
from Web.models import Containers, Inventory


class ContainerAttachmentTest(unittest.TestCase):
    def _validate(self, locations, *, parent_chain=(None,), descendants=None):
        session = MagicMock()
        containers = [SimpleNamespace(parent_container_id=parent_id) for parent_id in parent_chain]
        inventory_query = MagicMock()
        inventory_query.populate_existing.return_value = inventory_query
        inventory_query.with_for_update.return_value = inventory_query
        inventory_query.filter.return_value = inventory_query
        inventory_query.order_by.return_value = inventory_query
        inventory_query.all.return_value = [SimpleNamespace(quantity=2, location_id=value) for value in locations]
        container_query = MagicMock()
        container_query.populate_existing.return_value = container_query
        container_query.with_for_update.return_value = container_query
        container_query.filter.return_value = container_query
        container_query.first.side_effect = containers + containers
        session.query.side_effect = lambda model: container_query if model is Containers else inventory_query
        with patch.object(service, "_collect_descendant_container_ids", side_effect=lambda _session, root: (descendants or {}).get(root, [])):
            service.assert_container_attachment_colocated(session, "CHILD", "PARENT")
        return inventory_query

    def test_parent_and_child_at_different_locations_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "same location"):
            self._validate(["PACK_IN", "SHIP01"])

    def test_colocated_hierarchy_can_attach(self):
        self._validate(["SHIP01", "SHIP01"])

    def test_empty_containers_can_attach(self):
        self._validate([])
        self._validate(["SHIP01"])

    def test_parent_ancestors_and_both_subtrees_are_checked(self):
        query = self._validate(
            ["SHIP01"], parent_chain=("GRANDPARENT", None),
            descendants={"GRANDPARENT": ["PARENT", "SIBLING"], "CHILD": ["GRANDCHILD"]},
        )
        criterion = query.filter.call_args.args[0]
        self.assertEqual(set(criterion.right.value), {"CHILD", "GRANDCHILD", "GRANDPARENT", "PARENT", "SIBLING"})

    def test_changed_parent_chain_is_rejected_after_lock_wait(self):
        session = MagicMock()
        query = MagicMock()
        query.populate_existing.return_value = query
        query.with_for_update.return_value = query
        query.filter.return_value = query
        query.first.side_effect = [
            SimpleNamespace(parent_container_id=None),
            SimpleNamespace(parent_container_id="NEW-ROOT"),
        ]
        session.query.return_value = query
        with patch.object(service, "_collect_descendant_container_ids", return_value=[]):
            with self.assertRaisesRegex(ValueError, "hierarchy changed"):
                service.assert_container_attachment_colocated(session, "CHILD", "PARENT")

    def test_detachment_does_not_require_colocation(self):
        session = MagicMock()
        service.assert_container_attachment_colocated(session, "CHILD", None)
        session.query.assert_not_called()
