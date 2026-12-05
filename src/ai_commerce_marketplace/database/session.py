from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from ai_commerce_marketplace.core.config import settings

# pool_pre_ping: before a pooled connection is used, check that it still works. Without it, a
# database restart (or a dropped network connection) leaves dead connections in the pool, and
# every request fails until the app is restarted.
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_session():
    with SessionLocal() as session:
        yield session
