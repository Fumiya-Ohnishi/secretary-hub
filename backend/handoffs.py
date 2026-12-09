"""部署から部署への依頼を、秘書ハブがタスクにする(2026-12-08 社長「直して」)

50週の作り直しで、設計書に「数え直しはデータ分析部・実演はライティング部へ、秘書室が送る」と書いてあったのに、誰も起票せず、
材料の無いデザイン部の工程(T-959)を4回頼み直していた。
- 部署は作業報告の最後に「## 他の部署への依頼」の節を書く(1件ごとに ### 件名 と 部署・期限・中身・投稿・あと)
- 秘書ハブはそれを、作業の親(工程なら親タスク)の下の子タスク(未着手)にする。同じ親の下の子は期限の早い順に1つずつ部署へ頼まれる
- 材料待ちで残った自分の作業も、同じ節に自分の部署あてで書く(あと: に待つ依頼の件名)。そうした工程は、出来た分で完了にして先へ進める
"""
import datetime
import re
from typing import List

import company

SECTION = re.compile(r"^#{2,3}\s*(?:他の部署への依頼|部署への依頼|秘書室へ(?:の依頼)?)\s*$", re.M)
EMPTY = re.compile(r"^\s*[((]?\s*(?:なし|無し|特になし|ありません|該当なし|不要)\s*[))]?\s*[。.]?\s*$")
FIELDS = {"部署": "dept", "担当": "dept", "期限": "due", "中身": "body", "内容": "body", "やること": "body",
          "投稿": "posts", "使う投稿": "posts", "あと": "after", "待つ": "after", "資料": "source"}

FORMAT_HELP = """## 他の部署への依頼
### (件名: 何をするか1行。例: 50週 セナ107の材料: 修正ログの行数を12/07までで数え直す)
- 部署: (データ分析部・ライティング部・デザイン部 など)
- 期限: YYYY-MM-DD
- 中身: (何を・どこに保存するか。2文まで)
- 投稿: (この材料を使う投稿の番号。無ければ省く)
- あと: (先に終わっていてほしい依頼の件名。無ければ省く)"""

PROMPT = ("- 自分の部署では作れない材料(数え直し・実演・取材・別の部署の画像など)が要るときや、設計書・計画に「秘書室が○○部に送る」と書いたときは、"
          "data/tasks.md には書かず、最後のまとめのあとに「## 他の部署への依頼」を書く(秘書ハブが子タスクにして、期限の順に部署へ頼む)。"
          "材料が無くて残った自分の作業も、同じ節に自分の部署あてで1件書き、「あと:」に待つ依頼の件名を書く(出来た分はこの作業で仕上げて終える。"
          "材料を待って同じ作業を何度も頼み直されないため)。依頼が無いときは節ごと書かない\n" + FORMAT_HELP)


def _dept(name: str) -> str:
    import agent
    n = (name or "").strip().replace("部", "")
    for short, full in agent.DEPT_FULL.items():
        if n in (short, full.replace("部", "")) or n.startswith(short):
            return short
    return ""


def parse(text: str) -> List[dict]:
    m = SECTION.search(text or "")
    if not m:
        return []
    body = text[m.end():]
    nxt = re.search(r"^#{1,2}\s(?!#)", body, re.M)
    body = body[:nxt.start()] if nxt else body
    out, cur = [], None
    for line in body.splitlines():
        h = re.match(r"^#{3,4}\s*(.+?)\s*$", line)
        if h:
            cur = {"title": h.group(1).strip("()() ")}
            out.append(cur)
            continue
        f = re.match(r"^\s*[-・*]\s*([^::]{1,6})[::]\s*(.+)$", line)
        if f and cur is not None and f.group(1).strip() in FIELDS:
            k = FIELDS[f.group(1).strip()]
            cur[k] = (cur.get(k, "") + " " + f.group(2).strip()).strip()
    return [r for r in out if r.get("title") and not EMPTY.match(r["title"]) and _dept(r.get("dept", ""))]


def _due(text: str, today: datetime.date) -> str:
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text or "")
    if m:
        try:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            pass
    m = re.search(r"(\d{1,2})/(\d{1,2})", text or "")
    if m:
        try:
            return datetime.date(today.year, int(m.group(1)), int(m.group(2))).isoformat()
        except ValueError:
            pass
    return (today + datetime.timedelta(days=1)).isoformat()


async def from_job(job: dict) -> List[dict]:
    """作業が終わったあとに呼ぶ。作ったタスク(dict に dept を足したもの)を返す"""
    reqs = parse(job.get("output") or "")
    key = job.get("task_key") or ""
    if not reqs or not key or key.startswith("meeting:"):
        return []
    tasks = await company.list_tasks()
    by_key = {t["key"]: t for t in tasks}
    me = by_key.get(key) or {}
    if key.startswith(("routine:", "watch:")):
        # 定例の作業(翌週分の枠など)の依頼は、親なしのタスクにする(2026-12-09 企画編集部の材料の依頼3件が起票されなかった)
        parent = ""
        have = {t.get("title") for t in tasks if t.get("status") not in ("完了", "承認済み")}
    else:
        parent = ((me.get("parent") or [""])[0]) or key
        have = {t.get("title") for t in tasks if parent in (t.get("parent") or [])}
    today = datetime.date.today()
    src = f"{me.get('id', '')}「{job.get('title', '')}」"
    # 他の部署あてを先に起票する(同じ親の下の子は期限→番号の順に頼まれるので、材料が先に回る)
    reqs.sort(key=lambda r: _dept(r["dept"]) == job.get("department"))
    dues = {}
    made = []
    for r in reqs:
        title = r["title"][:120]
        dept = _dept(r["dept"])
        due = _due(r.get("due", ""), today)
        after = r.get("after", "")
        for t, d in dues.items():  # 待つ依頼より前の期限にしない
            if after and (t[:20] in after or after[:20] in t) and d > due:
                due = d
        dues[title] = due
        if title in have:
            continue
        note = (f"{src} からの依頼({today:%m/%d} 秘書ハブが起票)。{r.get('body', '')}"
                + (f" / 使う投稿: {r['posts']}" if r.get("posts") else "")
                + (f" / 先に終わっていてほしいもの: {after}" if after else "")
                + (f" / 資料: {r['source']}" if r.get("source") else ""))
        t = await company.create_task(title, dept, due, note=note, parent=parent,
                                      next_action=f"{dept}: " + (f"「{after[:30]}」が終わったら秘書が頼む" if after else "期限の順に秘書が頼む"))
        if t:
            made.append({**t, "dept": dept})
    return made
