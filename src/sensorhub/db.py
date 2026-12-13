"""Engine / session management shared by the API and the worker."""

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

# Without these, a connection attempt to a database pod that just disappeared
# can hang for many minutes (TCP retransmissions), freezing a migration or a
# worker loop. Fail fast instead and let the caller retry.
CONNECT_ARGS = {
    "connect_timeout": 5,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
}

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def init_engine(url: str, **kwargs: object) -> Engine:
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = create_engine(
        url,
        pool_pre_ping=True,
        connect_args=CONNECT_ARGS,
        **kwargs,  # type: ignore[arg-type]
    )
    _session_factory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("database engine not initialised; call init_engine() first")
    return _engine


def new_session() -> Session:
    if _session_factory is None:
        raise RuntimeError("database engine not initialised; call init_engine() first")
    return _session_factory()


def session_dependency() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    session = new_session()
    try:
        yield session
    finally:
        session.close()
