"""投稿づくりの工程(2026-12-07 社長「セナの投稿が下書きのままで作成されない。タスクを作って承認待ちになるように」)

下書き(枠)の投稿ファイルを、企画→ライティング→デザイン→映像→SNS運用→品質管理 の工程で仕上げる。
- 1つの親タスクの子として工程を起票し、逆算プラン(scheduler.save_plan)にする。前の工程が終わると秘書が次の部署に頼む
- 作る部署は下書きのまま次へ渡し、最後の品質管理部が点検して、合格した投稿だけ status を「承認待ち」にする(社長の承認は投稿セット画面・承認待ちの表で)
- 呼ばれる所: 水曜の「本アカウントの翌週分の投稿の枠」が終わったとき・秘書画面で社長が頼んだとき(make_post_plan)・一度だけの起票
"""
import datetime
from pathlib import Path
from typing import List, Optional

import company
import content

STEPS = [  # (担当, 工程名, 指示)
    ("企画", "題と中身を決める",
     "下の投稿ファイル(枠)の題・切り口・中身の筋を決めて、投稿ファイルに書く(週の目標と最新のリサーチに効くように。題が「企画会議で決める」の枠も、会議を待たずにここで決める)。"
     "枠の無い日・本数の足りない媒体があれば枠を足す。状態は下書きのまま"),
    ("ライティング", "原稿・台本・キャプション",
     "下の投稿ファイルの本文・台本・キャプション・note の本文を書き上げる(playbooks/post_format.md・媒体ごとの playbooks)。状態は下書きのまま"),
    ("デザイン", "カルーセル・画像・note の見出し画像",
     "下の投稿ファイルのうち、カルーセル・画像・note の見出し画像と本文の画像が要るものを作って書き出し、assets に書く。画像の要らない投稿は飛ばす。状態は下書きのまま"),
    ("映像", "リールの書き出し",
     "下の投稿ファイルのうち、Instagram のリールを Edits で仕上げ、Instagram 用(<名前>_igmusic.mp4)と TikTok・YouTube 用(<名前>.mp4)の2つを assets に書く(playbooks/edits_reel.md・P-128。声は VOICEVOX)。リールが無ければ何もせず終える。状態は下書きのまま"),
    ("SNS運用", "媒体ごとの仕上げ",
     "下の投稿ファイルのハッシュタグ・投稿時間(scheduled)・社長の投稿メモ(投稿の手順)をそろえる。状態は下書きのまま"),
    ("品質管理", "点検して承認待ちにする",
     "下の投稿ファイルを点検する(読者代表テスター・ファクトチェック・ブランド・コンプライアンス、最後に品質管理部長が合否)。"
     "不合格は作った部署の担当に直させて再判定(最大2回)。合格した投稿だけ status を「承認待ち」にする。"
     "直しきれない投稿は下書きのまま、理由を _check.md と報告の最初に書く"),
]


def _drafts(week: str, account: str, since: str) -> List[dict]:
    d = content.drafts_dir() / week
    out = []
    for p in sorted(d.glob("[0-9]*.md")) if d.exists() else []:
        try:
            post = content._post(p)
        except Exception:
            continue
        sch = (post["scheduled"] or "")[:10]
        if post["account"] != account or post["status"] != "下書き":
            continue
        if not sch[:4].isdigit() or sch < since:  # 予定日が無い(空けた枠)・もう過ぎた投稿は入れない
            continue
        out.append({"path": post["path"], "file": post["file"], "scheduled": post["scheduled"][:16], "platform": post["platform_ja"],
                    "title": post["title"][:40]})
    return out


def _workday_before(d: datetime.date, n: int) -> datetime.date:
    while n > 0:
        d -= datetime.timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def _dues(first_post: datetime.date, today: datetime.date, n: int) -> List[str]:
    """品質管理(承認待ちにする)は最初の投稿の2平日前(社長が見る日を1日残す)。工程はそこから1日ずつさかのぼる(今日より前にはしない)"""
    dues = [max(_workday_before(first_post, 2), today)]
    for _ in range(n - 1):
        dues.insert(0, max(_workday_before(dues[0], 1), today))
    return [x.isoformat() for x in dues]


async def make(week: str, account: str = "main", since: Optional[str] = None, parent: str = "") -> dict:
    """その週・そのアカウントの下書きを承認待ちまで仕上げる工程を起票する。下書きが無ければ何もしない"""
    import scheduler
    today = datetime.date.today()
    since = since or (today + datetime.timedelta(days=1)).isoformat()
    if not (company.COMPANY_DIR / "data" / "goals" / account / "week" / f"{week}.json").exists():  # 投稿づくりは週の目標が立ってから(P-121)
        return {"created": False, "reason": f"{week} の {account} の週の目標がまだありません(水曜 9:00 に立ててから作ります)"}
    posts = _drafts(week, account, since)
    if not posts:
        return {"created": False, "reason": f"{week} の {account} に、仕上げる下書き(予定日が {since} 以降)はありません"}
    label = company.account_short(account) if hasattr(company, "account_short") else account
    title = f"{week} {label}の投稿づくり(下書き{len(posts)}本を承認待ちまで)"
    if any(p.get("title") == title for p in scheduler._load(scheduler.PLANS_FILE, {}).values()):
        return {"created": False, "reason": f"「{title}」はもう起票してあります"}
    files = "\n".join(f"- {p['path']}({p['platform']}・{p['scheduled']}・{p['title']})" for p in posts)
    steps_def = STEPS if any("【枠】" in p["title"] or "決める" in p["title"] for p in posts) else STEPS[1:]  # 題が決まっていれば企画は飛ばす
    first = min(datetime.date.fromisoformat(p["scheduled"][:10]) for p in posts)
    dues = _dues(first, today, len(steps_def))
    plan = "P" + datetime.datetime.now().strftime("%m%d%H%M%S")
    root_key = parent
    if not root_key:  # 起動し直しで途中で止まった起票があれば、その親を使う(子の無い親が2つできないように)
        try:
            for t in await company.list_tasks():
                if t.get("title") == title and t.get("status") not in ("完了", "承認済み"):
                    if t.get("children"):
                        return {"created": False, "reason": f"「{title}」はもう起票してあります({t.get('id', '')})"}
                    root_key = t["key"]
                    break
        except Exception:
            pass
    if not root_key:
        root = await company.create_task(title, "秘書", dues[-1], status="進行中",
                                         note=f"逆算プラン {plan} の親。下書きの投稿を、企画→ライティング→デザイン→映像→SNS運用→品質管理の順に仕上げ、合格した投稿を承認待ちにする。"
                                              f"前の工程が終わると秘書が次の部署に自動で頼む。対象:\n{files}",
                                         next_action="秘書: 工程を順に部署へ頼む(最後に品質管理部が承認待ちにする)")
        root_key = root["key"]
    steps, made = [], []
    for n, ((dept, name, instr), due) in enumerate(zip(steps_def, dues), 1):
        full = (f"{instr}。予定日の早い投稿から先に仕上げる。アカウント: {account}(投稿ファイルの account: {account})。"
                f"週の目標 data/goals/{account}/week/{week}.json を読む。対象の投稿ファイル:\n{files}")
        t = await company.create_task(f"{week} {label}の投稿づくり: {name}", dept, due,
                                      note=f"[自動 {plan}-{n}] {full}", parent=root_key,
                                      next_action=f"{dept}: 前の工程が終わったら秘書が頼む" if n > 1 else "")
        steps.append({"n": n, "key": t["key"], "instruction": full})
        made.append(t.get("id", ""))
    scheduler.save_plan(plan, title, steps)
    return {"created": True, "plan": plan, "title": title, "posts": len(posts), "tasks": made, "dues": dues}


ONCE_FILE = Path(__file__).resolve().parent / "data" / "postplan_2026-12-07.done"


async def run_once() -> dict:
    """一度だけ(2026-12-07 社長): 下書きのまま止まっている本アカウントの今週の投稿(明日以降の分)の工程を起票する。来週分は水曜に作る"""
    if ONCE_FILE.exists():
        return {"skipped": True}
    out = {}
    for wk in (content.current_week(0),):
        try:
            out[wk] = await make(wk, "main")
        except Exception as e:
            out[wk] = {"created": False, "reason": str(e)}
            print("投稿づくりの工程を起票できませんでした:", wk, e)
            return out  # Notion に届かないときは印を付けず、次の起動でやり直す
    ONCE_FILE.parent.mkdir(exist_ok=True)
    ONCE_FILE.write_text(repr(out))
    print("投稿づくりの工程:", {k: v.get("title") or v.get("reason") for k, v in out.items()})
    try:
        import scheduler
        await scheduler.advance()
    except Exception:
        pass
    return out
