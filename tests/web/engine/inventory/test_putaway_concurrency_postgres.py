import os
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from unittest.mock import patch

from sqlalchemy import create_engine, event, text
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema
from sqlalchemy.orm import sessionmaker

from Web import config
from Web.engine.inventory import service
from Web.models import (Allocations, Containers, GlobalSettings, Inventory, LocationLocks,
                        Locations, LocationTypes, ReasonCodeTypeLink)


@unittest.skipUnless(
    os.environ.get("WT_RUN_POSTGRES_CONCURRENCY_TESTS") == "1",
    "set WT_RUN_POSTGRES_CONCURRENCY_TESTS=1 to run PostgreSQL lock tests",
)
class PutawayPostgresConcurrencyTest(unittest.TestCase):
    def setUp(self):
        self.schema = "putaway_test_" + uuid4().hex
        self.base_engine = create_engine(
            os.environ.get("WT_POSTGRES_TEST_URL", config.SQLALCHEMY_DATABASE_URI),
            connect_args={"application_name": "putaway_concurrency_test"},
        )
        self.engine = self.base_engine.execution_options(
            schema_translate_map={"wms": self.schema, "engine": self.schema}
        )
        # Existing scenario SQL and ORM statements must both use disposable
        # tables. No warehouse fixtures or production sequences are modified.
        @event.listens_for(self.base_engine, "before_cursor_execute", retval=True)
        def isolate_sql(_connection, _cursor, statement, parameters, _context, _many):
            return statement.replace("wms.", self.schema + ".").replace("engine.", self.schema + "."), parameters

        self.addCleanup(self._drop_test_schema)
        with self.engine.begin() as connection:
            connection.execute(CreateSchema(self.schema))
            for model in (Locations, LocationTypes, LocationLocks, Containers, Inventory,
                          Allocations, GlobalSettings, ReasonCodeTypeLink):
                connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
            # Retain the FK that makes concurrent child insertion acquire a
            # key-share lock on the parent under test.
            connection.execute(text(
                "ALTER TABLE wms.containers ADD FOREIGN KEY (parent_container_id) REFERENCES wms.containers(id)"
            ))
            connection.execute(text("ALTER TABLE wms.containers ALTER COLUMN version SET DEFAULT 1"))
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.Session() as session:
            session.add_all([
                LocationTypes(id="TEST", explode_container=False),
                Inventory(product_id="TEST-SKU", owner_id="TEST-OWNER", quantity=1),
                ReasonCodeTypeLink(reason_code="TEST-LOCK", type_code="LOCATION_LOCK", active=True),
            ])
            session.commit()
        suffix = uuid4().hex[:12]
        self.source_id = f"WTPS{suffix}"
        self.destination_id = f"WTPD{suffix}"
        self.root_id = f"WTPR{suffix}"
        self.child_id = f"WTPC{suffix}"
        self.other_parent_id = f"WTPO{suffix}"
        self.added_child_id = f"WTPA{suffix}"
        self.created_location_lock_ids = []

        with self.engine.begin() as connection:
            sample = connection.execute(
                text(
                    "SELECT product_id, owner_id "
                    "FROM wms.inventory "
                    "WHERE product_id IS NOT NULL AND owner_id IS NOT NULL "
                    "LIMIT 1"
                )
            ).first()
            if sample is None:
                self.skipTest("PostgreSQL database has no product/owner inventory fixture")
            self.product_id, self.owner_id = sample
            location_type_id = connection.execute(
                text("SELECT id FROM wms.location_types ORDER BY id LIMIT 1")
            ).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO wms.locations (id, location_type_id, location_lock_id) "
                    "VALUES (:source, :location_type, NULL), "
                    "       (:destination, :location_type, NULL)"
                ),
                {
                    "source": self.source_id,
                    "destination": self.destination_id,
                    "location_type": location_type_id,
                },
            )
            connection.execute(
                text(
                    "INSERT INTO wms.containers (id, parent_container_id) "
                    "VALUES (:root, NULL), (:child, :root), (:other_parent, NULL)"
                ),
                {
                    "root": self.root_id,
                    "child": self.child_id,
                    "other_parent": self.other_parent_id,
                },
            )
            self.root_inventory_id = connection.execute(
                text(
                    "INSERT INTO wms.inventory "
                    "(product_id, owner_id, location_id, container_id, quantity, creation_date) "
                    "VALUES (:product, :owner, :location, :container, 5, now()) RETURNING id"
                ),
                {
                    "product": self.product_id,
                    "owner": self.owner_id,
                    "location": self.source_id,
                    "container": self.root_id,
                },
            ).scalar_one()
            self.child_inventory_id = connection.execute(
                text(
                    "INSERT INTO wms.inventory "
                    "(product_id, owner_id, location_id, container_id, quantity, creation_date) "
                    "VALUES (:product, :owner, :location, :container, 7, now()) RETURNING id"
                ),
                {
                    "product": self.product_id,
                    "owner": self.owner_id,
                    "location": self.source_id,
                    "container": self.child_id,
                },
            ).scalar_one()

    def _drop_test_schema(self):
        try:
            with self.base_engine.begin() as connection:
                connection.execute(DropSchema(self.schema, cascade=True, if_exists=True))
        finally:
            self.base_engine.dispose()

    def _move(self):
        session = self.Session()
        try:
            session.execute(text("SET LOCAL lock_timeout = '5s'"))
            with patch.object(service.db, "session", session):
                return service.move_container(
                    self.root_id,
                    self.destination_id,
                    allocation_policy=service.CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED,
                    expected_source_location_id=self.source_id,
                    expected_inventory_ids=f"{self.root_inventory_id},{self.child_inventory_id}",
                    expected_total_quantity=12,
                    change_source="test.putaway.concurrent",
                )
        finally:
            session.close()

    def _inventory_locations(self):
        with self.engine.connect() as connection:
            return connection.execute(
                text(
                    "SELECT id, location_id FROM wms.inventory "
                    "WHERE id IN (:root_inventory, :child_inventory) ORDER BY id"
                ),
                {
                    "root_inventory": self.root_inventory_id,
                    "child_inventory": self.child_inventory_id,
                },
            ).all()

    def test_nested_attachment_locks_root_before_children_to_avoid_move_deadlock(self):
        root_locked = threading.Event()
        allow_move = threading.Event()
        original_collect = service._collect_descendant_container_ids

        def pause_after_root_lock(session, root_id):
            if root_id == self.root_id and not root_locked.is_set():
                session.query(Containers.id).filter(Containers.id == root_id).with_for_update().all()
                root_locked.set()
                if not allow_move.wait(timeout=5):
                    raise TimeoutError("test did not release the move")
            return original_collect(session, root_id)

        def attach_to_nested_parent():
            with self.Session() as session:
                session.execute(text("SET LOCAL lock_timeout = '5s'"))
                service.assert_container_attachment_colocated(session, self.other_parent_id, self.child_id)
                session.get(Containers, self.other_parent_id).parent_container_id = self.child_id
                session.commit()

        with patch.object(service, "_collect_descendant_container_ids", side_effect=pause_after_root_lock):
            with ThreadPoolExecutor(max_workers=2) as executor:
                move_future = executor.submit(self._move)
                self.assertTrue(root_locked.wait(timeout=5))
                attach_future = executor.submit(attach_to_nested_parent)
                time.sleep(0.25)
                self.assertFalse(attach_future.done())
                allow_move.set()
                move_future.result(timeout=5)
                attach_future.result(timeout=5)
        with self.Session() as session:
            self.assertEqual(session.get(Containers, self.other_parent_id).parent_container_id, self.child_id)
        self.assertEqual({location for _, location in self._inventory_locations()}, {self.destination_id})

    def test_attachment_waits_for_root_move_then_rejects_new_location_mismatch(self):
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE wms.containers SET parent_container_id = NULL WHERE id = :child"),
                               {"child": self.child_id})
        hierarchy_locked = threading.Event()
        allow_move = threading.Event()
        original_lock_locations = service._lock_move_locations

        def pause_after_hierarchy_lock(session, location_ids):
            hierarchy_locked.set()
            if not allow_move.wait(timeout=5):
                raise TimeoutError("test did not release the move")
            return original_lock_locations(session, location_ids)

        def move_root():
            with self.Session() as session:
                session.execute(text("SET LOCAL lock_timeout = '5s'"))
                with patch.object(service.db, "session", session):
                    return service.move_container(self.root_id, self.destination_id)

        def attach():
            with self.Session() as session:
                session.execute(text("SET LOCAL lock_timeout = '5s'"))
                service.assert_container_attachment_colocated(session, self.child_id, self.root_id)
                session.get(Containers, self.child_id).parent_container_id = self.root_id
                session.commit()

        with patch.object(service, "_lock_move_locations", side_effect=pause_after_hierarchy_lock):
            with ThreadPoolExecutor(max_workers=2) as executor:
                move_future = executor.submit(move_root)
                self.assertTrue(hierarchy_locked.wait(timeout=5))
                attachment_future = executor.submit(attach)
                time.sleep(0.25)
                self.assertFalse(attachment_future.done(), "attachment did not wait for the root move")
                allow_move.set()
                move_future.result(timeout=5)
                with self.assertRaisesRegex(ValueError, "same location"):
                    attachment_future.result(timeout=5)
        with self.Session() as session:
            self.assertIsNone(session.get(Containers, self.child_id).parent_container_id)
            self.assertEqual(session.get(Inventory, self.root_inventory_id).location_id, self.destination_id)
            self.assertEqual(session.get(Inventory, self.child_inventory_id).location_id, self.source_id)

    def test_concurrent_destination_in_lock_blocks_then_rejects_without_movement(self):
        blocker = self.engine.connect()
        transaction = blocker.begin()
        try:
            blocker.execute(
                text("SELECT id FROM wms.locations WHERE id = :id FOR UPDATE"),
                {"id": self.destination_id},
            )
            reason_code = blocker.execute(
                text(
                    "SELECT reason_code FROM wms.reason_code_type_links "
                    "WHERE type_code = 'LOCATION_LOCK' AND active = true LIMIT 1"
                )
            ).scalar()
            if reason_code is None:
                self.skipTest("No active LOCATION_LOCK reason code is configured")
            location_lock_id = blocker.execute(
                text(
                    "INSERT INTO wms.location_locks "
                    "(reason_code, comment, in_lock, out_lock, status, created_at) "
                    "VALUES (:reason, 'putaway concurrency test', true, false, 'ACTIVE', now()) "
                    "RETURNING id"
                ),
                {"reason": reason_code},
            ).scalar_one()
            self.created_location_lock_ids.append(location_lock_id)
            blocker.execute(
                text(
                    "UPDATE wms.locations SET location_lock_id = :location_lock_id "
                    "WHERE id = :id"
                ),
                {"location_lock_id": location_lock_id, "id": self.destination_id},
            )

            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(self._move)
                time.sleep(0.25)
                self.assertFalse(future.done(), "move did not wait for the destination row lock")
                transaction.commit()
                with self.assertRaisesRegex(ValueError, "has an IN lock"):
                    future.result(timeout=5)
        finally:
            if transaction.is_active:
                transaction.rollback()
            blocker.close()

        self.assertEqual(
            {location for _inventory_id, location in self._inventory_locations()},
            {self.source_id},
        )

    def test_concurrent_child_reparent_blocks_discovery_then_stale_snapshot_rejects(self):
        blocker = self.engine.connect()
        transaction = blocker.begin()
        try:
            blocker.execute(
                text(
                    "UPDATE wms.containers SET parent_container_id = :other_parent "
                    "WHERE id = :child"
                ),
                {"other_parent": self.other_parent_id, "child": self.child_id},
            )
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(self._move)
                time.sleep(0.25)
                self.assertFalse(future.done(), "move did not wait for the child container row lock")
                transaction.commit()
                with self.assertRaisesRegex(ValueError, "contents changed"):
                    future.result(timeout=5)
        finally:
            if transaction.is_active:
                transaction.rollback()
            blocker.close()

        self.assertEqual(
            {location for _inventory_id, location in self._inventory_locations()},
            {self.source_id},
        )

    def test_concurrent_child_add_waits_until_hierarchy_move_commits(self):
        hierarchy_locked = threading.Event()
        allow_move = threading.Event()
        original_lock_locations = service._lock_move_locations

        def pause_after_hierarchy_lock(session, location_ids):
            hierarchy_locked.set()
            if not allow_move.wait(timeout=5):
                raise TimeoutError("test did not release the move")
            return original_lock_locations(session, location_ids)

        def add_child():
            with self.engine.begin() as connection:
                connection.execute(text("SET LOCAL lock_timeout = '5s'"))
                connection.execute(
                    text(
                        "INSERT INTO wms.containers (id, parent_container_id) "
                        "VALUES (:child, :root)"
                    ),
                    {"child": self.added_child_id, "root": self.root_id},
                )

        with patch.object(service, "_lock_move_locations", side_effect=pause_after_hierarchy_lock):
            with ThreadPoolExecutor(max_workers=2) as executor:
                move_future = executor.submit(self._move)
                self.assertTrue(hierarchy_locked.wait(timeout=5))
                child_future = executor.submit(add_child)
                time.sleep(0.25)
                self.assertFalse(child_future.done(), "child insert did not wait for the root lock")
                allow_move.set()
                result = move_future.result(timeout=5)
                child_future.result(timeout=5)

        self.assertEqual(result["moved_quantity"], 12)
        self.assertEqual(
            {location for _inventory_id, location in self._inventory_locations()},
            {self.destination_id},
        )


if __name__ == "__main__":
    unittest.main()
