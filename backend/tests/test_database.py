from collections.abc import Callable

from app.core.config import Settings
from app.core.database import create_db_engine


def test_engine_keeps_bound_values_out_of_errors_and_logs(
    make_settings: Callable[..., Settings],
) -> None:
    # Bound values are customer data (names, chat text, address payloads).
    # Without this, SQLAlchemy appends "[parameters: (...)]" to every DB error.
    engine = create_db_engine(make_settings())

    assert engine.sync_engine.hide_parameters is True
