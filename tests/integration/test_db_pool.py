"""A database connection that died while it sat in the pool must not fail the next request."""

from sqlalchemy import NullPool, create_engine, text

from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.database.session import engine


def test_a_dropped_pooled_connection_is_replaced():
    with engine.connect() as conn:
        pid = conn.execute(text("select pg_backend_pid()")).scalar_one()
    # The connection is back in the pool. End its server process from a separate engine, the
    # way a database restart does. NullPool keeps this connection out of the app's pool.
    admin = create_engine(settings.database_url, poolclass=NullPool)
    try:
        with admin.connect() as other:
            other.execute(text("select pg_terminate_backend(:pid)"), {"pid": pid})
    finally:
        admin.dispose()

    with engine.connect() as conn:  # would raise OperationalError without pool_pre_ping
        assert conn.execute(text("select 1")).scalar_one() == 1
