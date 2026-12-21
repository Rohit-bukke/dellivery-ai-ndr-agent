"""Base SQLAlchemy repository helper."""

from __future__ import annotations

from sqlalchemy.orm import Session


class BaseRepository:
    """Common session holder for repositories."""

    def __init__(self, session: Session) -> None:
        self.session = session
