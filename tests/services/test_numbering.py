from daol_mes.models import Partner
from daol_mes.services import numbering


def _p(**kw):
    d = dict(code="C", name="n", partner_type="purchase")
    d.update(kw)
    return Partner(**d)


def test_next_id_empty_is_1(db_session):
    assert numbering.next_id(db_session, Partner) == 1


def test_next_id_is_max_plus_1(db_session):
    db_session.add_all([_p(id=3, code="a"), _p(id=7, code="b")])
    db_session.flush()
    assert numbering.next_id(db_session, Partner) == 8


def test_assign_next_id_sets_id(db_session):
    assert numbering.assign_next_id(db_session, _p(code="a")) == 1
    assert numbering.assign_next_id(db_session, _p(code="b")) == 2


def test_assign_after_deleting_last_reuses_id(db_session):
    objs = [_p(code=c) for c in "abc"]
    for o in objs:
        numbering.assign_next_id(db_session, o)
    db_session.delete(objs[2])
    db_session.commit()
    assert numbering.assign_next_id(db_session, _p(code="d")) == 3


def test_sequence_synced_after_assign(db_session):
    numbering.assign_next_id(db_session, _p(code="a"))
    numbering.assign_next_id(db_session, _p(code="b"))
    other = _p(code="c")
    db_session.add(other)
    db_session.flush()
    assert other.id == 3
