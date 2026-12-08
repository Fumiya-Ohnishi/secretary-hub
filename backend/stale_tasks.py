"""閉じ忘れのタスクを秘書ハブが自動で閉じる(2026-12-08 社長 A)

12/08 の棚卸しで、済んでいるのに開いたままのタスクが13件見つかった。原因は2つ:
- 再起動などで止まった作業を「(再開)」「(再々開)」の別タスクで頼み直し、最後の回が終わっても前の回が開いたまま
- 投稿を一から作り直したとき、消した投稿だけを相手にする古いタスクが開いたまま(秘書ハブが消えた投稿を頼み直すおそれ)

1) close_siblings: 作業が完了・承認待ちになったら、同じ作業の別の回(件名から「(再開)」などを外すと同じ)を完了にする
2) close_gone_posts: 週に1回、相手の投稿ファイルが全部消えた(git の履歴で消したと分かる)タスクを完了にする
"""
import re
import subprocess
from pathlib import Path
from typing import List, Set

import company

OPEN = ("未着手", "進行中", "差し戻し")
RETRY_RE = re.compile(r"[(（]\s*(?:[再々]+開|\d+\s*回目の再開|再開\s*\d*|再起動後[^)）]*)\s*[)）]")


def base_title(title: str) -> str:
    return re.sub(r"\s+", " ", RETRY_RE.sub("", title or "")).strip()


async def close_siblings(key: str) -> List[str]:
    """key のタスクと同じ作業の別の回で、まだ開いているものを完了にする。閉じた ID を返す"""
    tasks = await company.list_tasks()
    me = next((t for t in tasks if t["key"] == key), None)
    if not me:
        return []
    base = base_title(me["title"])
    if len(base) < 8:  # 短すぎる件名は取り違えるので閉じない
        return []
    retried = base != me["title"].strip()
    closed = []
    for t in tasks:
        if t["key"] == key or t.get("status") not in OPEN or t.get("assignee") != me.get("assignee"):
            continue
        if base_title(t["title"]) != base:
            continue
        # 元の回どうし(どちらにも「再開」が無い同じ件名)は別の仕事のことがあるので、どちらかが再開の回のときだけ閉じる
        if not retried and base_title(t["title"]) == t["title"].strip():
            continue
        if t.get("children_open"):
            continue
        await company.update_task(t["key"], status="完了", next_action="秘書: 同じ作業の別の回で済んだので閉じた",
                                  append_note=f"同じ作業の {me.get('id') or key} が済んだので閉じた(秘書ハブ)")
        closed.append(t.get("id") or t["key"])
    return closed


def _deleted_posts(week: str) -> Set[str]:
    """git の履歴で、その週のフォルダから消した投稿ファイルの番号"""
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=false", "log", "--diff-filter=D", "--name-only", "--format=",
                            "--", f"content/drafts/{week}/"], cwd=str(company.COMPANY_DIR),
                           capture_output=True, text=True, timeout=60)
    except Exception:
        return set()
    return {m.group(1) for line in r.stdout.splitlines()
            if (m := re.match(rf"content/drafts/{week}/(\d+)_[^/]*\.md$", line.strip()))}


def _numbers(text: str, week: str = "") -> Set[str]:
    """「60〜63」「X 77・90」「2026-50-60」のような投稿番号を拾う"""
    out: Set[str] = set()
    text = re.sub(r"\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])(?!\d)", " ", text)  # 日付
    text = re.sub(r"\d{4}-\d{2}-(\d+)", r" \1 ", text)  # 2026-50-60 = 50週の60
    if week:  # おばけ50-60 = 50週の60
        text = re.sub(rf"(?<!\d){week[-2:]}-(\d{{2,3}})(?!\d)", r" \1 ", text)
    text = re.sub(r"\d{1,2}:\d{2}", " ", text)  # 時刻
    for a, b in re.findall(r"(?<!\d)(\d{2,3})\s*[〜~ー-]\s*(\d{2,3})(?!\d)", text):
        if int(a) < int(b) <= int(a) + 20:
            out.update(str(n) for n in range(int(a), int(b) + 1))
    out.update(re.findall(r"(?<![\d./:-])(\d{2,3})(?![\d./%円時分秒件本枚日週行回点])", text))
    return out


async def close_gone_posts() -> List[str]:
    """相手の投稿ファイルが全部消えた(作り直しで消した)タスクを完了にする。閉じた ID を返す"""
    tasks = await company.list_tasks()
    year = __import__("datetime").date.today().isocalendar()[0]
    closed = []
    for t in tasks:
        if t.get("status") not in OPEN or t.get("children_open") or t.get("assignee") in ("社長", "秘書"):
            continue
        m = re.search(r"(?<!\d)(\d{2})\s*週", t["title"])
        if not m:
            continue
        week = f"{year}-{m.group(1)}"
        folder = company.COMPANY_DIR / "content" / "drafts" / week
        if not folder.is_dir():
            continue
        memo = company.COMPANY_DIR / "data" / "handoff" / f"{t['key']}.md"
        head = memo.read_text(encoding="utf-8").splitlines()[0] if memo.exists() else ""
        nums = _numbers(t["title"] + " " + head, week)
        if not nums:
            continue
        gone = _deleted_posts(week)
        alive = {p.name.split("_")[0] for p in folder.glob("[0-9]*_*.md")}
        # 書いてある番号が全部「消した投稿」で、今は1つも無いときだけ閉じる(番号の取り違えを防ぐ)
        if nums <= gone and not (nums & alive):
            await company.update_task(t["key"], status="完了", next_action="秘書: 相手の投稿が作り直しで消えたので閉じた",
                                      append_note=f"相手の投稿 {'・'.join(sorted(nums))} は作り直しで消えたので閉じた(秘書ハブ・週1の見回り)")
            closed.append(t.get("id") or t["key"])
    return closed
