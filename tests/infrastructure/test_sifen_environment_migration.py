"""Revision 20261129_18 records each document's and event's environment."""

from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from alembic import command
from kilasifen.infrastructure.db.session import build_engine
from kilasifen.testing.database import managed_test_database_url

_BEFORE = "20261118_17"
_REVISION = "20261129_18"


def _config(url: str) -> Config:
    repo_root = Path(__file__).resolve().parents[2]
    config = Config(str(repo_root / "alembic.ini"))
    config.set_main_option("script_location", str(repo_root / "alembic"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def _seed_rows(url: str) -> None:
    engine = build_engine(url)
    with engine.begin() as connection:
        for emitter_id, ruc, dv, environment in (
            ("emitter-test", "44444401", "7", "test"),
            ("emitter-production", "80111111", "0", "production"),
        ):
            connection.execute(
                text(
                    "INSERT INTO emitters (id, ruc, dv, legal_name, tax_environment,"
                    " status) VALUES (:id, :ruc, :dv, 'EMISOR FICTICIO SA',"
                    " :environment, 'active')"
                ),
                {"id": emitter_id, "ruc": ruc, "dv": dv, "environment": environment},
            )
            connection.execute(
                text(
                    "INSERT INTO documents (id, emitter_id, document_type,"
                    " internal_status) VALUES (:id, :emitter, 'factura', 'approved')"
                ),
                {"id": f"doc-{emitter_id}", "emitter": emitter_id},
            )
            connection.execute(
                text(
                    "INSERT INTO events (id, emitter_id, document_id, event_type,"
                    " status) VALUES (:id, :emitter, :document, 'cancel_document',"
                    " 'approved')"
                ),
                {
                    "id": f"event-{emitter_id}",
                    "emitter": emitter_id,
                    "document": f"doc-{emitter_id}",
                },
            )
    engine.dispose()


def _recorded(url: str, table: str) -> dict[str, str]:
    engine = build_engine(url)
    with engine.connect() as connection:
        rows = dict(
            connection.execute(text(f"SELECT id, sifen_environment FROM {table}")).all()
        )
    engine.dispose()
    return rows


def _columns(url: str, table: str) -> set[str]:
    engine = build_engine(url)
    with engine.connect() as connection:
        names = set(
            connection.execute(text(f"SELECT * FROM {table}")).keys()
        )
    engine.dispose()
    return names


def test_existing_rows_take_their_emitters_environment_down_and_up_again(
    monkeypatch, tmp_path: Path
) -> None:
    with managed_test_database_url(tmp_path=tmp_path, name="env_record") as url:
        monkeypatch.setenv("KILA_SIFEN_DATABASE_URL", url)
        config = _config(url)
        command.upgrade(config, _BEFORE)
        _seed_rows(url)

        command.upgrade(config, _REVISION)
        assert _recorded(url, "documents") == {
            "doc-emitter-test": "test",
            "doc-emitter-production": "production",
        }
        assert _recorded(url, "events") == {
            "event-emitter-test": "test",
            "event-emitter-production": "production",
        }

        command.downgrade(config, _BEFORE)
        assert "sifen_environment" not in _columns(url, "documents")
        assert "sifen_environment" not in _columns(url, "events")
        assert set(_recorded_ids(url)) == {
            "doc-emitter-test",
            "doc-emitter-production",
        }

        command.upgrade(config, _REVISION)
        assert _recorded(url, "documents")["doc-emitter-production"] == "production"
        assert _recorded(url, "events")["event-emitter-test"] == "test"


def test_a_row_without_environment_is_refused_after_the_revision(
    monkeypatch, tmp_path: Path
) -> None:
    with managed_test_database_url(tmp_path=tmp_path, name="env_not_null") as url:
        monkeypatch.setenv("KILA_SIFEN_DATABASE_URL", url)
        command.upgrade(_config(url), "head")
        _seed_one_emitter(url)

        engine = build_engine(url)
        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO documents (id, emitter_id, document_type,"
                        " internal_status) VALUES ('orphan', 'emitter-test',"
                        " 'factura', 'queued')"
                    )
                )
        engine.dispose()


def _recorded_ids(url: str) -> list[str]:
    engine = build_engine(url)
    with engine.connect() as connection:
        ids = [row[0] for row in connection.execute(text("SELECT id FROM documents"))]
    engine.dispose()
    return ids


def _seed_one_emitter(url: str) -> None:
    engine = build_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO emitters (id, ruc, dv, legal_name, tax_environment,"
                " status) VALUES ('emitter-test', '44444401', '7',"
                " 'EMISOR FICTICIO SA', 'test', 'active')"
            )
        )
    engine.dispose()
