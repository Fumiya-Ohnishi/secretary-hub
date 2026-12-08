"""部署が勝手に「出さない・減らす・空ける・ずらす」を決めていないかの点検(2026-12-08 社長
「なんで部署が勝手に決めれるようにしてんの? 確認しろって言ってるよね? 毎日投稿をやろうとしてるのに勝手に変えられては意味がなくなる」)。

作業のあとに、作業報告と、作業で書き換えた投稿・設計・予定のファイルの「足した行」を見る。
投稿を出さない・枠を空ける・本数を減らす・日時をずらす、と部署が決めた文があり、社長の答え・指示を根拠にしていなければ、
社長の確認(確認待ち)を自動で作る。選択肢は「A 予定どおり出す(部署に作らせる)⭐ / B 部署の案のとおり」。
答えが出るまで、その作業は完了にしない(確認待ちの子があるので進行中のまま)。
投稿ファイルの削除と scheduled(投稿日時)の書き換えも同じに扱う。"""
import re
import subprocess
from typing import List, Optional

import company

WATCH = re.compile(r"^(content/drafts/|content/calendar\.md|strategy/proposals/|data/goals/)")
POST = re.compile(r"^content/drafts/\d{4}-\d{2}/\d+[^/]*\.md$")
DROP = re.compile(r"(出さない|出さず|出すのをやめ|出すのは?やめ|空ける|空けた|空けて|見送|取りやめ|取り止め|中止|延期|投稿しない|置かない"
                  r"|減らす|減らした|減らして|ずらす|ずらした|ずらして|後ろに回|来週に回|翌週に回|外した|外す)")
CTX = re.compile(r"(投稿|リール|カルーセル|note|Threads|スレッド|ツリー|X |枠|本数|\d{1,2}/\d{1,2}|scheduled|予定|出す|(?<!\d)\d{2,3}(?=\s*(は|を|の|・|も|と)))")
# 社長の答え・指示・決まりを根拠にした文は対象外(社長が決めたことを書いているだけ)
GROUNDED = re.compile(r"(社長(が|の答え|の指示|の判断|の承認|が選|は)|P-\d{3}|T-\d{3,4}\s*(の答え|で社長)|答え\s*[ABC])")
ASK_SECTION = re.compile(r"^#{1,3}\s*社長への確認.*?(?=^#{1,2}\s(?!#)|\Z)", re.S | re.M)


def _added_lines(path: str) -> List[str]:
    root = str(company.COMPANY_DIR)
    try:
        tracked = subprocess.run(["git", "ls-files", "--error-unmatch", path], cwd=root, capture_output=True).returncode == 0
        if not tracked:
            return (company.COMPANY_DIR / path).read_text(encoding="utf-8", errors="replace").splitlines()
        out = subprocess.run(["git", "diff", "-U0", "HEAD", "--", path], cwd=root, capture_output=True, text=True).stdout
    except Exception:
        return []
    return [l[1:] for l in out.splitlines() if l.startswith("+") and not l.startswith("+++")] + \
           [f"(消した行) {l[1:]}" for l in out.splitlines() if l.startswith("-") and not l.startswith("---") and l[1:].startswith("scheduled:")]


def candidates(job: dict, deleted: Optional[List[str]] = None) -> List[str]:
    text = ASK_SECTION.sub("", job.get("output") or "")
    lines = [l.strip() for l in text.splitlines()]
    for f in job.get("changed_files") or []:
        if WATCH.match(f) and f.endswith(".md"):
            lines += [l.strip() for l in _added_lines(f)]
    found = []
    for l in lines:
        if l.startswith("(消した行) scheduled:"):
            found.append(f"投稿日時を書き換えた: 前は {l.split('scheduled:', 1)[1].strip()}")
        elif DROP.search(l) and CTX.search(l) and not GROUNDED.search(l):
            found.append(l[:160])
    for f in deleted or []:
        if POST.match(f):
            found.append(f"投稿ファイルを消した: {f}")
    out, seen = [], set()
    for x in found:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out[:8]


async def _confirm(job: dict, lines: List[str]) -> List[str]:
    """AI が使えるときは、本当に部署が「出さない・減らす・ずらす」を決めた文かを確かめる(誤報で社長の手をとらない)"""
    import agent
    if not agent.API_KEY or not lines:
        return lines
    system = ("次の各行は、SNS 運用会社の部署の作業報告や投稿ファイルの文。部署が自分で『投稿を出さない・枠を空ける・本数を減らす・"
              "投稿日時をずらす』と決めた(または決めたことを書いた)行の番号だけを、カンマ区切りで返す。"
              "社長の答え・指示に従っただけの行、決まりの説明、ほかの人の名前を出さないなど投稿の本数・日時と関係ない行は入れない。無ければ「なし」")
    numbered = "\n".join(f"{i + 1}. {l}" for i, l in enumerate(lines))
    try:
        raw = await agent._one_shot(system, numbered, max_tokens=100, model=agent.ROUTINE_MODEL)
    except Exception:
        return lines
    nums = {int(n) for n in re.findall(r"\d+", raw or "")}
    return [l for i, l in enumerate(lines) if i + 1 in nums]


async def check(job: dict, deleted: Optional[List[str]] = None) -> List[dict]:
    """勝手に決めた跡があれば社長の確認を作り、作ったタスクを返す"""
    if (job.get("task_key") or "").startswith(("meeting:", "routine:", "chat:")):
        return []
    lines = await _confirm(job, candidates(job, deleted))
    if not lines:
        return []
    import president_asks
    title = (job.get("title") or "部署の作業")[:40]
    ask = {
        "title": f"部署が「{title}」で投稿を出さない・減らす・ずらすと書いた件を、予定どおり出すか",
        "background": "部署が社長に聞かずに次のように決めていました(P-140 違反の疑い): " + " / ".join(lines),
        "options": "A 予定どおり出す(部署に作らせる) / B 部署の案のとおりにする",
        "recommend": "A。毎日投稿の決まりを守るため",
        "if_no_answer": "A として進める(予定どおり作る)",
    }
    return await president_asks.create_tasks(job, [ask])
