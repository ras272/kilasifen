"""Declaring a last number and numbering a document never interleave (PostgreSQL).

Both take the emitter row lock and then the sequence row lock, so whichever
comes second waits for the first to commit and then sees its result.
"""

import os
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pytest

from kilasifen.application.documents.numbering_series_service import (
    NumberingSeriesService,
)
from kilasifen.application.emitters.guards import require_active_emitter
from kilasifen.domain.common.errors import ConflictError
from kilasifen.domain.emitters.models import Emitter
from kilasifen.infrastructure.db.base import Base
from kilasifen.infrastructure.db.models import DocumentModel
from kilasifen.infrastructure.db.repositories.document_numbering_sequences import (
    SqlAlchemyDocumentNumberingSequenceRepository,
)
from kilasifen.infrastructure.db.repositories.emitters import (
    SqlAlchemyEmitterRepository,
)
from kilasifen.infrastructure.db.session import (
    build_engine,
    build_session_factory,
    session_scope,
)
from kilasifen.testing.database import managed_test_database_url

pytestmark = pytest.mark.requires_postgres

EMITTER_ID = "emitter-race"
SERIES = {
    "emitter_id": EMITTER_ID,
    "establishment": "001",
    "point": "001",
    "document_type": "factura",
}
#: Long enough for the waiting thread to reach the lock, far below lock_timeout.
SETTLE_SECONDS = 0.5


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator:
    if not os.getenv("KILA_SIFEN_TEST_DATABASE_URL"):
        pytest.skip("KILA_SIFEN_TEST_DATABASE_URL is required for Postgres race tests.")
    with managed_test_database_url(tmp_path=tmp_path, name="numbering_race") as url:
        engine = build_engine(url)
        Base.metadata.create_all(engine)
        factory = build_session_factory(engine)
        now = datetime.now(timezone.utc)
        with session_scope(factory) as session:
            SqlAlchemyEmitterRepository(session).save(
                Emitter(
                    id=EMITTER_ID,
                    external_id="erp-race",
                    ruc="44444401",
                    dv="7",
                    legal_name="EMISOR FICTICIO SA",
                    tax_environment="test",
                    status="active",
                    csc=None,
                    csc_id=None,
                    created_at=now,
                    updated_at=now,
                )
            )
        yield factory


def _declare(session_factory, last_number: int, hold: threading.Event | None = None):
    """Declare a last number; with ``hold``, keep the transaction open until set."""

    with session_scope(session_factory) as session:
        service = NumberingSeriesService(
            sequence_repository=SqlAlchemyDocumentNumberingSequenceRepository(session),
            emitter_repository=SqlAlchemyEmitterRepository(session),
        )
        series = service.set_last_number(
            **SERIES,
            last_number=last_number,
            consumer_id=None,
            credential_id=None,
        )
        if hold is not None:
            hold.wait(10)
        return series


def _number_document(
    session_factory,
    *,
    numbered: threading.Event | None = None,
    hold: threading.Event | None = None,
) -> int:
    """Number and store a document the way document creation does."""

    with session_scope(session_factory) as session:
        require_active_emitter(SqlAlchemyEmitterRepository(session), EMITTER_ID)
        sequences = SqlAlchemyDocumentNumberingSequenceRepository(session)
        number = sequences.reserve_next_number(**SERIES)
        session.add(
            DocumentModel(
                emitter_id=EMITTER_ID,
                document_type="factura",
                establishment="001",
                point="001",
                document_number=number,
                internal_status="queued",
                sifen_environment="test",
            )
        )
        session.flush()
        if numbered is not None:
            numbered.set()
        if hold is not None:
            hold.wait(10)
        return number


def test_a_declaration_waits_for_a_document_being_numbered_and_then_refuses(
    session_factory,
) -> None:
    numbered, release = threading.Event(), threading.Event()
    with ThreadPoolExecutor(max_workers=2) as executor:
        document = executor.submit(
            _number_document, session_factory, numbered=numbered, hold=release
        )
        assert numbered.wait(10)
        declaration = executor.submit(_declare, session_factory, 1542)
        time.sleep(SETTLE_SECONDS)

        assert not declaration.done(), "the declaration must wait for the lock"
        release.set()

        assert document.result() == 1
        with pytest.raises(ConflictError) as raised:
            declaration.result()
    assert raised.value.code == "numbering.series_in_use"


def test_a_document_waits_for_a_declaration_and_continues_from_it(
    session_factory,
) -> None:
    release = threading.Event()
    with ThreadPoolExecutor(max_workers=2) as executor:
        declaration = executor.submit(_declare, session_factory, 1542, release)
        time.sleep(SETTLE_SECONDS)
        document = executor.submit(_number_document, session_factory)
        time.sleep(SETTLE_SECONDS)

        assert not document.done(), "numbering must wait for the declaration"
        release.set()

        assert declaration.result().next_number == 1543
        assert document.result() == 1543


def test_two_declarations_at_once_are_applied_one_after_the_other(
    session_factory,
) -> None:
    values = range(100, 110)
    with ThreadPoolExecutor(max_workers=10) as executor:
        results = list(executor.map(lambda n: _declare(session_factory, n), values))

    assert sorted(series.last_number for series in results) == list(range(100, 110))
    assert _number_document(session_factory) - 1 in range(100, 110)
