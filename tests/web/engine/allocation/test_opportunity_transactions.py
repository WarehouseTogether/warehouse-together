import pytest
from sqlalchemy.orm import Session

from Web.engine.allocation import opportunities as ops


@pytest.mark.parametrize("release,commit,expected", [
    (True, True, {"outer", "inner"}), (True, False, set()),
    (False, True, {"outer"}), (False, False, set()),
])
def test_only_outer_commit_publishes(monkeypatch, release, commit, expected):
    monkeypatch.setattr(ops, "_committed", ops._Pending())
    monkeypatch.setattr(ops, "_schedule", lambda: None)
    with Session() as session:
        session.begin()
        ops.register_allocation_opportunity(session, "move", location_ids=["outer"])
        savepoint = session.begin_nested()
        ops.register_allocation_opportunity(session, "move", location_ids=["inner"])
        savepoint.commit() if release else savepoint.rollback()
        assert not ops.pending_opportunities()
        session.commit() if commit else session.rollback()
        assert set(ops.pending_opportunities().locations) == expected
