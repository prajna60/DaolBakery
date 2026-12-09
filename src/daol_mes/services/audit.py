from sqlalchemy.orm import Session

from daol_mes.models import AuditLog
from daol_mes.timeutil import now_kst


def record(db: Session, user_id: int | None, table: str, row_id: int, action: str,
           before: dict | None, after: dict | None) -> None:
    """감사 로그 행을 추가한다 (commit은 호출자가 한다)."""
    db.add(AuditLog(at=now_kst(), user_id=user_id, table_name=table, row_id=row_id,
                    action=action, before=before, after=after))
