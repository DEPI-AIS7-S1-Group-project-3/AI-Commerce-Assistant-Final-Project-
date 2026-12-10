import pytest

from ai_commerce_marketplace.core.config import Settings

PSYCOPG = "postgresql+psycopg://app:pw@db.example:5432/ai_commerce"


@pytest.mark.parametrize(
    "given",
    [
        "postgresql://app:pw@db.example:5432/ai_commerce",  # Render's connection string
        "postgres://app:pw@db.example:5432/ai_commerce",  # Heroku-style
        PSYCOPG,
    ],
)
def test_a_plain_postgres_url_gets_the_psycopg_driver(given):
    assert Settings(database_url=given).database_url == PSYCOPG


def test_another_driver_or_database_is_left_alone():
    for url in ("postgresql+asyncpg://a@h/db", "sqlite:///x.db"):
        assert Settings(database_url=url).database_url == url
