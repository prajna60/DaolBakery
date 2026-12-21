"""신규 입력 화면의 id 자동 채번(현재 최대 id + 1)."""
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from daol_mes.db import Base


def next_id(db: Session, model: type[Base]) -> int:
    """화면 미리보기용 다음 id. 읽기 전용이다."""
    return (db.scalar(select(func.max(model.id))) or 0) + 1


def assign_next_id(db: Session, obj: Base) -> int:
    """테이블을 잠근 채 최대 id + 1 을 obj 에 지정해 저장(flush)하고, 시퀀스를 맞춘다."""
    table = type(obj).__tablename__  # 모델에서 오는 값이라 외부 입력이 아니다
    db.execute(text(f'LOCK TABLE "{table}" IN SHARE ROW EXCLUSIVE MODE'))
    obj.id = next_id(db, type(obj))
    db.add(obj)
    db.flush()
    db.execute(text(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                    f'(SELECT max(id) FROM "{table}"))'))
    return obj.id
