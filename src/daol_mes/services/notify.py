import json

from sqlalchemy import text
from sqlalchemy.orm import Session


def send(db: Session, channel: str, payload: dict) -> None:
    """PostgreSQL NOTIFY. 트랜잭션이 커밋될 때 전달된다."""
    db.execute(text("SELECT pg_notify(:c, :p)"),
               {"c": channel, "p": json.dumps(payload, ensure_ascii=False, default=str)})
