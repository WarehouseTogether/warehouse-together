"""One transaction around code that commits for itself.

Imports save each record with the same functions as the rest of the system, and
many of those commit. Inside ``one_transaction`` such a commit only releases a
savepoint, so a file can be tried out and undone, or saved all together, and a
record that fails takes nothing else with it.
"""

from __future__ import annotations

from contextlib import contextmanager

from Web.database import db
from Web.engine.allocation.opportunities import WAITING_KEY, _Pending, hand_over


@contextmanager
def one_transaction(*, save: bool, lock=None):
    """Point ``db.session`` at one outer transaction, saved only if ``save`` and nothing raises.

    ``lock`` runs on the connection first: locks taken there outlast the savepoints.
    """
    base = db.session.session_factory.class_
    engine = db.engine
    connection = engine.connect()

    class Session(base):
        def get_bind(self, *args, **kwargs):
            return connection

    outer = connection.begin()
    registry = db.session.registry
    before = registry()
    waiting = _Pending()
    session = None
    try:
        if lock is not None:
            lock(connection)
        session = Session(**{**db.session.session_factory.kw, "bind": connection,
                             "join_transaction_mode": "create_savepoint"})
        session.info[WAITING_KEY] = waiting
        registry.set(session)
        yield session
        session.commit()
        if save:
            outer.commit()
        else:
            outer.rollback()
    finally:
        registry.set(before)
        if session is not None:
            session.close()
        if outer.is_active:
            outer.rollback()
        connection.close()
        before.expire_all()
    if save:
        hand_over(waiting)
