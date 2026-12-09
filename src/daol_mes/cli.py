import argparse
import getpass
import sys

from sqlalchemy import select

from daol_mes.config import load_settings
from daol_mes.db import make_engine, make_session_factory
from daol_mes.models import User
from daol_mes.security import hash_password


def create_admin(login: str, name: str, password: str, session_factory) -> None:
    with session_factory() as db:
        if db.scalar(select(User.id).where(User.login_id == login)):
            raise SystemExit(f"이미 존재하는 아이디입니다: {login}")
        db.add(User(login_id=login, name=name, role="admin",
                    password_hash=hash_password(password), active=True))
        db.commit()


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="daol_mes.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    ca = sub.add_parser("create-admin", help="관리자 계정 생성")
    ca.add_argument("--login", required=True)
    ca.add_argument("--name", required=True)
    args = p.parse_args(argv)
    if args.cmd == "create-admin":
        pw = getpass.getpass("비밀번호: ")
        if not pw or pw != getpass.getpass("비밀번호 확인: "):
            sys.exit("비밀번호가 비어 있거나 일치하지 않습니다.")
        sf = make_session_factory(make_engine(load_settings().db.url))
        create_admin(args.login, args.name, pw, sf)
        print(f"관리자 계정을 만들었습니다: {args.login}")


if __name__ == "__main__":
    main()
