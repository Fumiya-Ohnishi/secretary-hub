"""目標タブ(2026-12-07 社長 A): 月と週の目標・実績・PDCA・施策の効き目を見る。

- 中身は ai-company/data/goals/<アカウント>/month/YYYY-MM.json と week/YYYY-WW.json(形は data/goals/README.md)
  アカウントごとに立てる(2026-12-07 社長)。全社(アカウントに付かない目標)は data/goals/month・week のまま
- 週は ISO 週(月曜はじまり)。週が入る月は、その週の月曜の月で決める
- data/improvements.md の行のうち、確認日・判定日がその週に入るものも「この週に判定する施策」として並べる
"""
import datetime
import json
import re
from typing import Dict, List, Optional

import company

GOALS = company.COMPANY_DIR / "data" / "goals"
ACCOUNTS = company.COMPANY_DIR / "data" / "account_sets.json"
ALL = "all"  # 全社


def accounts() -> List[dict]:
    try:
        acc = json.loads(ACCOUNTS.read_text())
    except Exception:
        acc = [{"id": "main", "short": "セナ"}]
    return [{"id": a["id"], "label": a.get("short") or a.get("label") or a["id"]} for a in acc] + [{"id": ALL, "label": "全社"}]


def _dir(account: str):
    return GOALS if account == ALL else GOALS / account


def goal_file(account: str, kind: str, period: str):
    return _dir(account) / kind / f"{period}.json"


def next_week_id(d: Optional[datetime.date] = None, offset: int = 1) -> str:
    d = d or datetime.date.today()
    return _week_id(d + datetime.timedelta(days=7 * offset))
IMPROVEMENTS = company.COMPANY_DIR / "data" / "improvements.md"


def _week_range(period: str):
    y, w = (int(x) for x in period.split("-"))
    mon = datetime.date.fromisocalendar(y, w, 1)
    return mon, mon + datetime.timedelta(days=6)


def _week_id(d: datetime.date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-{w:02d}"


def _weeks_of_month(month: str) -> List[str]:
    y, m = (int(x) for x in month.split("-"))
    d = datetime.date(y, m, 1)
    d += datetime.timedelta(days=(7 - d.weekday()) % 7)  # その月の最初の月曜
    out = []
    while d.month == m:
        out.append(_week_id(d))
        d += datetime.timedelta(days=7)
    return out


def _load(account: str, kind: str, period: str) -> Optional[dict]:
    p = goal_file(account, kind, period)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text())
    except Exception as e:  # 壊れたファイルは画面で知らせる
        return {"kind": kind, "period": period, "status": "読めない", "error": f"{p.name}: {e}"}
    data["file"] = str(p.relative_to(company.COMPANY_DIR))
    return data


def _improvements_due(start: datetime.date, end: datetime.date) -> List[dict]:
    """improvements.md の行で、確認日・判定日・判定(…日付)がこの週に入るもの"""
    if not IMPROVEMENTS.exists():
        return []
    out, head = [], ""
    for line in IMPROVEMENTS.read_text().splitlines():
        m = re.match(r"^##\s+(.+)", line)
        if m:
            head = m.group(1).strip()
            continue
        if not line.startswith("- "):
            continue
        hits = set()
        for m in re.finditer(r"(?:確認日|判定日?|第1判定|最終|再発確認日)\s*[::]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2})", line):
            s = m.group(1)
            try:
                d = datetime.date.fromisoformat(s) if "-" in s else datetime.date(start.year, *map(int, s.split("/")))
            except ValueError:
                continue
            if start <= d <= end:
                hits.add(d.isoformat())
        if hits:
            text = line[2:].strip()
            stopped = "【停止" in text
            out.append({"account": head, "text": text, "due": sorted(hits), "stopped": stopped})
    return out


def overview(month: Optional[str] = None, week: Optional[str] = None, account: str = "main") -> Dict:
    today = datetime.date.today()
    accs = accounts()
    if account not in {a["id"] for a in accs}:
        account = accs[0]["id"]
    base = _dir(account)
    if week and not month:
        month = _week_range(week)[0].strftime("%Y-%m")
    month = month or today.strftime("%Y-%m")
    weeks = _weeks_of_month(month)
    if not week or week not in weeks:
        cur = _week_id(today)
        week = cur if cur in weeks else (weeks[-1] if weeks and month < today.strftime("%Y-%m") else weeks[0])
    start, end = _week_range(week)
    months = sorted({p.stem for p in (base / "month").glob("*.json")} | {today.strftime("%Y-%m"), month})
    week_files = {p.stem for p in (base / "week").glob("*.json")}
    return {
        "account": account, "accounts": accs,
        "month": month, "week": week, "today": today.isoformat(),
        "current_month": today.strftime("%Y-%m"), "current_week": _week_id(today),
        "months": months,
        "weeks": [{"id": w, "range": f"{_week_range(w)[0]:%m/%d}〜{_week_range(w)[1]:%m/%d}", "has": w in week_files} for w in weeks],
        "month_goals": _load(account, "month", month),
        "week_goals": _load(account, "week", week),
        "week_range": f"{start.isoformat()}〜{end.isoformat()}",
        "improvements_due": _improvements_due(start, end),
    }
