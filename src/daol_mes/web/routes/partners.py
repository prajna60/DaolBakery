import re

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from daol_mes.excel import Sheet, to_xlsx, xlsx_response
from daol_mes.labels import LABELS, label
from daol_mes.models import Item, Partner, User
from daol_mes.services import numbering
from daol_mes.sorting import natural_key
from daol_mes.timeutil import now_kst
from daol_mes.web.deps import current_user, flash, get_db, render
from daol_mes.web.paging import paginate

router = APIRouter()
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TYPES = LABELS["partner_type"]
HEADERS = ["코드", "거래처명", "구분", "사업자번호", "대표자", "전화", "주소", "담당자", "담당자전화", "담당자이메일", "비고", "사용"]


def _filtered(db: Session, q: str, partner_type: str):
    stmt = select(Partner).order_by(Partner.code)
    if q.strip():
        stmt = stmt.where(Partner.name.ilike(f"%{q.strip()}%"))
    if partner_type in TYPES:
        stmt = stmt.where(Partner.partner_type == partner_type)
    return sorted(db.scalars(stmt).all(), key=lambda p: natural_key(p.code))


@router.get("/partners", response_class=HTMLResponse)
def list_partners(request: Request, q: str = "", partner_type: str = "", page: str = "1",
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    pg = paginate(_filtered(db, q, partner_type), page)
    return render(request, "partners/list.html", user, partners=pg.rows, pg=pg,
                  types=TYPES, q=q, partner_type=partner_type)


@router.get("/partners.xlsx")
def partners_xlsx(q: str = "", partner_type: str = "",
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = [[p.code, p.name, label("partner_type", p.partner_type), p.biz_no, p.ceo, p.phone, p.address,
             p.contact, p.contact_phone, p.contact_email, p.memo, "사용" if p.active else "사용안함"]
            for p in _filtered(db, q, partner_type)]
    name = f"거래처_{now_kst():%Y%m%d}.xlsx"
    return xlsx_response(to_xlsx([Sheet("거래처", HEADERS, rows)]), name)


def _form(request, user, db, target, status_code=200, **ctx):
    next_id = None if target else numbering.next_id(db, Partner)
    return render(request, "partners/form.html", user, status_code, target=target, types=TYPES,
                  next_id=next_id, **ctx)


def _get_or_404(db: Session, partner_id: int) -> Partner:
    p = db.get(Partner, partner_id)
    if p is None:
        raise HTTPException(status_code=404, detail="거래처를 찾을 수 없습니다.")
    return p


@router.get("/partners/new", response_class=HTMLResponse)
def new_form(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _form(request, user, db, None)


@router.get("/partners/{partner_id}/edit", response_class=HTMLResponse)
def edit_form(partner_id: int, request: Request, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    return _form(request, user, db, _get_or_404(db, partner_id))


def _form_fields(
    code: str = Form(""), name: str = Form(""), partner_type: str = Form("purchase"),
    biz_no: str = Form(""), ceo: str = Form(""), phone: str = Form(""), address: str = Form(""),
    contact: str = Form(""), contact_phone: str = Form(""), contact_email: str = Form(""),
    memo: str = Form(""),
) -> dict:
    return locals()


def _save(request, user, db, target, f, active):
    errors: list[str] = []
    code, name = f["code"].strip(), f["name"].strip()
    if not code or not name:
        errors.append("코드와 거래처명을 입력하세요.")
    if f["partner_type"] not in TYPES:
        errors.append("구분을 선택하세요.")
    email = f["contact_email"].strip()
    if email and not EMAIL_RE.match(email):
        errors.append("담당자 이메일 형식이 올바르지 않습니다.")
    current_id = target.id if target else None
    if code and (other := db.scalar(select(Partner.id).where(Partner.code == code))) and other != current_id:
        errors.append("이미 사용 중인 코드입니다.")
    if errors:
        return _form(request, user, db, target, error=" ".join(errors), values={**f, "active": active})
    data = dict(code=code, name=name, partner_type=f["partner_type"])
    for k in ("biz_no", "ceo", "phone", "address", "contact", "contact_phone", "contact_email", "memo"):
        data[k] = f[k].strip() or None
    if target is None:
        target = Partner()
    for k, v in data.items():
        setattr(target, k, v)
    target.active = active
    if target.id is None:
        numbering.assign_next_id(db, target)
    db.commit()
    return RedirectResponse("/partners", status_code=303)


@router.post("/partners")
def create(request: Request, f: dict = Depends(_form_fields),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _save(request, user, db, None, f, True)


@router.post("/partners/{partner_id}")
def update(partner_id: int, request: Request, f: dict = Depends(_form_fields),
           active: str | None = Form(None), user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    return _save(request, user, db, _get_or_404(db, partner_id), f, bool(active))


@router.post("/partners/{partner_id}/delete")
def delete(partner_id: int, request: Request, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    p = _get_or_404(db, partner_id)
    if db.scalar(select(Item.id).where(Item.supplier_id == p.id).limit(1)) is not None:
        p.active = False
        flash(request, "사용 이력이 있어 사용안함으로 변경했습니다.")
    else:
        db.delete(p)
        flash(request, "삭제했습니다.")
    db.commit()
    return RedirectResponse("/partners", status_code=303)
