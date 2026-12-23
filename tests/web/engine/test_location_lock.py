import sys
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.engine.location_lock import (
    _normalize_lock_directions,
    _prepare_out_lock_allocations,
    assert_location_allows_in,
    assert_location_allows_out,
    location_lock_blocks_allocation,
    location_lock_blocks_in,
    location_lock_blocks_out,
)
from Web.models import Allocations, LocationLocks, Locations, TaskDetail


class _FakeQuery:
    def __init__(self, *, all_result=None, first_result=None, scalar_result=None):
        self._all_result = all_result if all_result is not None else []
        self._first_result = first_result
        self._scalar_result = scalar_result

    def join(self, *_args, **_kwargs):
        return self

    def filter(self, *_args, **_kwargs):
        return self

    def with_for_update(self):
        return self

    def all(self):
        return self._all_result

    def first(self):
        return self._first_result

    def scalar(self):
        return self._scalar_result


class _FakeSession:
    def __init__(self, queries):
        self._queries = list(queries)

    def query(self, *_args, **_kwargs):
        if not self._queries:
            raise AssertionError("Unexpected extra query")
        return self._queries.pop(0)

    def flush(self):
        pass


class LocationLockHelperTest(unittest.TestCase):
    def test_location_lock_schema_is_location_specific(self):
        self.assertEqual(LocationLocks.__tablename__, "location_locks")
        self.assertNotIn("type", LocationLocks.__table__.columns)
        self.assertNotIn("lock_status", Locations.__table__.columns)
        self.assertIn("in_lock", LocationLocks.__table__.columns)
        self.assertIn("out_lock", LocationLocks.__table__.columns)
        self.assertIn("location_lock_id", Locations.__table__.columns)
        foreign_key = next(iter(Locations.__table__.c.location_lock_id.foreign_keys))
        self.assertEqual(foreign_key.target_fullname, "wms.location_locks.id")

    def test_location_lock_helpers_match_expected_directions(self):
        in_lock_record = SimpleNamespace(in_lock=True, out_lock=False)
        out_lock_record = SimpleNamespace(in_lock=False, out_lock=True)

        self.assertTrue(location_lock_blocks_in(in_lock_record))
        self.assertFalse(location_lock_blocks_out(in_lock_record))
        self.assertFalse(location_lock_blocks_allocation(in_lock_record))

        self.assertFalse(location_lock_blocks_in(out_lock_record))
        self.assertTrue(location_lock_blocks_out(out_lock_record))
        self.assertTrue(location_lock_blocks_allocation(out_lock_record))

    def test_location_lock_requires_at_least_one_blocked_direction(self):
        with self.assertRaisesRegex(ValueError, "At least one"):
            _normalize_lock_directions(False, False)

        self.assertEqual(_normalize_lock_directions(True, True), (True, True))

    def test_assert_location_allows_in_blocks_in_locked_location(self):
        location = SimpleNamespace(
            id="A-01-01",
            location_lock_id=55,
            location_lock=SimpleNamespace(status="ACTIVE", in_lock=True, out_lock=False),
        )
        session = _FakeSession([_FakeQuery(first_result=location)])

        with self.assertRaisesRegex(ValueError, "has an IN lock"):
            assert_location_allows_in(session, "A-01-01", operation="receive stock into this location")

    def test_assert_location_allows_out_blocks_out_locked_location(self):
        location = SimpleNamespace(
            id="A-01-01",
            location_lock_id=55,
            location_lock=SimpleNamespace(status="ACTIVE", in_lock=False, out_lock=True),
        )
        session = _FakeSession([_FakeQuery(first_result=location)])

        with self.assertRaisesRegex(ValueError, "has an OUT lock"):
            assert_location_allows_out(session, "A-01-01", operation="move stock out of this location")

    def test_prepare_out_lock_allocations_releases_allocated_rows(self):
        allocation_one = SimpleNamespace(id=10, status="ALLOCATED", last_updated=None, allocation_type="PICK", orderline_id=None)
        allocation_two = SimpleNamespace(id=11, status="ALLOCATED", last_updated=None, allocation_type=None, orderline_id=None)
        session = _FakeSession(
            [
                _FakeQuery(all_result=[allocation_one, allocation_two]),
                _FakeQuery(scalar_result=0),
            ]
        )

        with patch(
            "Web.engine.inventory.service.release_allocations",
            return_value={"released_allocation_ids": [10, 11]},
        ) as release:
            released_ids = _prepare_out_lock_allocations(session, ["A-01-01"])

        self.assertEqual(released_ids, [10, 11])
        # Every ALLOCATED reservation goes through the one release function, whole.
        release.assert_called_once_with(session, [(allocation_one, None), (allocation_two, None)])

    def test_prepare_out_lock_allocations_rejects_open_task_details(self):
        allocation = SimpleNamespace(id=15, status="ALLOCATED", last_updated=None)
        session = _FakeSession(
            [
                _FakeQuery(all_result=[allocation]),
                _FakeQuery(scalar_result=1),
            ]
        )

        with self.assertRaisesRegex(ValueError, "open task details exist"):
            _prepare_out_lock_allocations(session, ["A-01-01"])


if __name__ == "__main__":
    unittest.main()
