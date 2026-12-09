LABELS: dict[str, dict[str, str]] = {
    "role": {"admin": "관리자", "operator": "작업자"},
    "partner_type": {"purchase": "매입", "sales": "매출", "both": "겸용"},
    "item_type": {"product": "제품", "semi": "반제품", "raw": "원자재", "sub": "부자재"},
    "run_status": {"running": "진행중", "unclosed": "미종료", "done": "완료"},
    "source": {"plc": "PLC", "manual": "수동", "scale": "저울", "web": "웹", "collector": "수집기"},
    "session_status": {"open": "진행중", "closed": "종료"},
    "result": {"pass": "합격", "under": "미달", "over": "초과"},
    "flag": {"normal": "정상", "double": "동시적재 의심", "abnormal": "비정상"},
    "sample_state": {"recorded": "기록", "pending": "확인필요", "ignored": "제외"},
    "level": {"info": "정보", "warning": "경고", "error": "오류"},
    "device": {"plc": "PLC", "scale": "저울"},
}


def label(kind: str, code: str) -> str:
    return LABELS.get(kind, {}).get(code, code)
