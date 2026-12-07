"""一度だけ(2026-12-08 社長 P-129): 50週の 12/9〜の投稿を、週の目標から1から作り直す

社長「目標に対しての投稿を1から作成しなおして明日以降の投稿を作り直してほしい。昨日と今日で決めた手順で心理学やマーケティング理論を使用して設計して、
部署ごとに試作を考えて設計をもとに投稿を作成しなおしてほしい。今ある投稿していないものや承認済みの投稿は削除して作り直したい」
- Mac の上で動かす(部署の作業と同じ場所で消すので、自動保存の書き換えがぶつからない)
1. 50週の投稿ファイルのうち、投稿済み以外(下書き・承認待ち・承認済み)を消す(git の履歴には残る)
2. 前の工程(T-943 とその子・T-952 とその子)を締める
3. アカウントごとに、目標の立て直し→設計→部署ごとの試作と本番→点検(承認待ち)の工程を起票して、部署に順に頼む
"""
import datetime
import re
from pathlib import Path

import company

WEEK = "2026-50"
DONE_FILE = Path(__file__).resolve().parent / "data" / "rebuild_2026-50.done"
CLOSE = ("T-943", "T-944", "T-945", "T-946", "T-947", "T-948", "T-952", "T-953", "T-954")
CLOSE_TREES = ("T-885", "T-891", "T-943", "T-952")  # 前の「緊急仕上げ」と工程。子・孫(続き・社長への確認)もまとめて締める
DESIGN_DIR = "strategy/proposals/2026-12-08_50週の作り直し"
ACCOUNTS = {"main": ("セナ", 101), "sub": ("段取りおばけ", 201)}


def _core(acc: str) -> str:
    label, start = ACCOUNTS[acc]
    extra = ("Instagram には秘書の画面(秘書ハブ)で「こんなことしてます」を見せる投稿も入れる(P-123)。"
             if acc == "main" else
             "本アカウント(定時AI・セナ)に触れない・AIで運営と書く・作った体験談を書かない(playbooks/sub/note.md・P-035〜P-037)。")
    return (f"50週の 12/8(火)〜12/13(日)の{label}(account: {acc})の投稿を、週の目標から1から作り直す(2026-12-08 社長 P-129)。"
            f"前の投稿は消した(投稿済みだけ残る。git の履歴にあるが写さない)。\n"
            f"守る手順: 週の目標 data/goals/{acc}/week/{WEEK}.json → 設計(knowledge/craft/marketing.md・psychology.md。ジョブ理論・気づきの5段階・"
            f"無料と有料の線引き・価値の方程式・信頼・無料→有料の8段階と、各ファイルの「点検の質問」)→ 部署ごとの試作 → 本番。"
            f"note は平日の毎日1本以上(12/8・9・10・11。P-120)・有料は980円以上で中身と特典で決める(P-125)・Threads・X・Instagram は告知だけにせずギブを入れる(P-122)。{extra}"
            f"リールは Edits で仕上げる(P-128・playbooks/edits_reel.md・P-110・P-118・P-119)。景品表示法の線(marketing.md §14)を守る。\n"
            f"設計書: {DESIGN_DIR}/{acc}_design.md。投稿ファイルは content/drafts/{WEEK}/ に番号 {start} から、account: {acc}、scheduled は 12/8〜12/13。"
            f"今日 12/8 の投稿を最優先で先に仕上げる(12/8 の枠が設計書に無ければ足す)。")


STEPS = [  # (担当, 工程名, 指示, 期限の日)
    ("戦略", "週の目標を立て直す",
     "data/goals/{acc}/week/2026-50.json を、作り直す前提で 12/9〜12/13 の目標に書き直す(3〜5個・数字か やる/やらない で判定できる形・今の値は出典つき。数字を作らない)。"
     "前の目標は note に1行で残す。投稿づくりに渡す一言(どの目標に効く投稿を何本・何を試すか)を pdca.plan に書く", 0),
    ("企画", "設計書と投稿の枠",
     "設計書を書く: 目標ごとに、どの投稿(媒体・形式・日時・本数)で効かせるか。1本ごとに、読者のジョブ・気づきの段階・使う心理学/マーケティングの原則とその使い方・"
     "ギブの中身・CTA を1行ずつ。編集長と企画プランナーで案を出し合い、採らなかった案と理由も残す。設計書のとおりに投稿ファイルの枠(題・切り口・中身の筋)を作る。状態は下書き", 0),
    ("ライティング", "試作と原稿",
     "試作: 設計書の形式ごと(リール台本・カルーセル・X・Threads・note)に、書き方の違う試作を2つずつ content/drafts/2026-50/_work/ に作り、上司が比べて型を決め、"
     "設計書に「採った型と理由」を書く。その型で全部の本文・台本・キャプション・note を書き上げ、点検の質問(marketing.md・psychology.md)で Yes/No を確かめて直す。状態は下書き", 0),
    ("デザイン", "試作と画像",
     "試作: カルーセルと note の見出し画像を、それぞれ2案ずつ content/output/2026-50/_work/ に作り、アートディレクターが選ぶ(選んだ理由を設計書に1行)。"
     "選んだ型で全部の画像を書き出し、assets に書く。状態は下書き", 1),
    ("映像", "試作とリール(Edits)",
     "試作: 最初のリールで Edits の作りを2通り試し(_work/)、映像ディレクターが選ぶ(選んだ理由を設計書に1行)。その作りで全リールを Edits で仕上げ、Instagram 用(<名前>_igmusic.mp4・Instagram の曲)と TikTok・YouTube 用(<名前>.mp4・いつもの BGM)の2つを assets に書く。"
     "Edits が開いていなければ報告の「## 社長への確認」に「Edits を開いてください」と書いて止める。状態は下書き", 1),
    ("SNS運用", "媒体ごとの仕上げ",
     "ハッシュタグ・投稿時間(scheduled)・社長の投稿メモ(投稿の手順)をそろえる。状態は下書き", 1),
    ("品質管理", "点検して承認待ちにする",
     "設計書どおりか・点検の質問(marketing.md・psychology.md)・事実と出典・ブランド・規約(PR表記・AI製の表示・景品表示法)を点検する。読者代表テスター・ファクトチェック・"
     "ブランド・コンプライアンスのあと品質管理部長が合否。不合格は作った部署の担当に直させて再判定(最大2回)。合格した投稿だけ status を「承認待ち」にする", 1),
]


def delete_posts() -> list:
    d = company.COMPANY_DIR / "content" / "drafts" / WEEK
    gone = []
    if (d / "_作り直し.md").exists():  # 消すのは1回だけ(やり直しで、作り直した新しい投稿を消さない)
        return []
    for p in sorted(d.glob("[0-9]*.md")) if d.exists() else []:
        if int(re.match(r"\d+", p.name).group()) > 100:  # 作り直しの投稿(101〜・201〜)は消さない
            continue
        try:
            head = p.read_text(encoding="utf-8")[:1500]
        except Exception:
            continue
        if any(f"\nstatus: {s}" in head for s in ("下書き", "承認待ち", "承認済み")):
            p.unlink()
            gone.append(p.name)
    if gone:
        (d / "_作り直し.md").write_text(
            f"# 50週の作り直し(2026-12-08 社長 P-129)\n\n12/9〜の投稿を週の目標から1から作り直すため、投稿済み以外の投稿ファイル {len(gone)}本を消した"
            f"(git の履歴に残る。写さない)。新しい投稿は セナ=101〜・段取りおばけ=201〜。設計書は {DESIGN_DIR}/。\n\n消したファイル: "
            + "、".join(gone) + "\n", encoding="utf-8")
    return gone


async def run_once() -> dict:
    if DONE_FILE.exists() or datetime.date.today() > datetime.date(2026, 12, 10):
        return {"skipped": True}
    import scheduler
    tasks = await company.list_tasks()
    by_id = {t.get("id"): t for t in tasks}
    by_key = {t["key"]: t for t in tasks}
    close = [by_id[i] for i in CLOSE if i in by_id]
    stack = [by_id[i] for i in CLOSE_TREES if i in by_id]
    while stack:
        t = stack.pop()
        close.append(t)
        stack += [by_key[k] for k in t.get("children") or [] if k in by_key and by_key[k] not in close]
    seen = set()
    for t in close:
        if t["key"] in seen:
            continue
        seen.add(t["key"])
        if t.get("status") not in ("完了", "承認済み"):
            await company.update_task(t["key"], status="完了", next_action="なし(作り直しに置き換え)",
                                      append_note="12/08 社長 P-129: 50週の 12/9〜の投稿を目標から1から作り直すため、この工程は締めた(新しい親「50週 12/9〜の投稿を目標から作り直す」)")
    gone = delete_posts()
    today = datetime.date.today()
    made = {}
    plans = scheduler._load(scheduler.PLANS_FILE, {})
    for acc, (label, _) in ACCOUNTS.items():
        title = f"50週 12/9〜の{label}の投稿を目標から作り直す(設計→試作→本番→承認待ち)"
        if any(p.get("title") == title for p in plans.values()):
            continue
        root = next((t for t in tasks if t.get("title") == title), None)  # 途中で止まった起票は、その親の続きから
        plan = "P" + datetime.datetime.now().strftime("%m%d%H%M%S") + acc[0]
        if not root:
            root = await company.create_task(title, "秘書", "2026-12-09", status="進行中",
                                             note=f"逆算プラン {plan} の親(2026-12-08 社長 P-129)。消した投稿: {len(gone)}本。前の工程(T-943・T-952)は締めた。{_core(acc)}",
                                             next_action="秘書: 工程を順に部署へ頼む(最後に品質管理部が承認待ちにする)")
        have = {t.get("title"): t for t in tasks if root["key"] in (t.get("parent") or [])}
        steps = []
        for n, (dept, name, instr, plus) in enumerate(STEPS, 1):
            due = (today + datetime.timedelta(days=plus)).isoformat()
            full = _core(acc) + "\nこの工程: " + instr.format(acc=acc)
            st = f"50週 {label}の作り直し: {name}"
            t = have.get(st) or await company.create_task(st, dept, due, note=f"[自動 {plan}-{n}] {full}", parent=root["key"],
                                                          next_action=f"{dept}: 前の工程が終わったら秘書が頼む" if n > 1 else "")
            steps.append({"n": n, "key": t["key"], "instruction": full})
        scheduler.save_plan(plan, title, steps)
        made[acc] = root.get("id")
    DONE_FILE.parent.mkdir(exist_ok=True)
    DONE_FILE.write_text(f"deleted={gone}\nplans={made}\n")
    print(f"50週の作り直し: 投稿 {len(gone)}本を消し、工程を起票 {made}")
    try:
        await scheduler.advance()
    except Exception:
        pass
    return {"deleted": gone, "plans": made}


WIDEN_FILE = Path(__file__).resolve().parent / "data" / "rebuild_2026-50_1208.done"
WIDEN_NOTE = ("12/08 社長「8日からの投稿を作成してもらわないといけなかった」: 作り直しは 12/8(火)〜12/13(日)。"
              "今日 12/8 の投稿(Threads 12:15 など)を最優先で先に仕上げる。12/8 の枠が設計書・投稿ファイルに無ければ足す")


def _widen_text(t: str) -> str:
    for a, b in (("12/9(水)〜12/13(日)", "12/8(火)〜12/13(日)"), ("(12/9・10・11。P-120)", "(12/8・9・10・11。P-120)"),
                 ("scheduled は 12/9〜12/13", "scheduled は 12/8〜12/13"),
                 ("予定日の早い投稿(12/9)から先に仕上げる。", "今日 12/8 の投稿を最優先で先に仕上げる(12/8 の枠が設計書に無ければ足す)。"),
                 ("12/9〜12/13 の目標", "12/8〜12/13 の目標")):
        t = t.replace(a, b)
    return t


async def widen_once() -> dict:
    """一度だけ(2026-12-08 社長): 作り直しの範囲を 12/9〜 から 12/8〜 に広げる(逆算プランの指示と、Notion の親・工程の備考)"""
    if WIDEN_FILE.exists() or datetime.date.today() > datetime.date(2026, 12, 9):
        return {"skipped": True}
    import scheduler
    plans = scheduler._load(scheduler.PLANS_FILE, {})
    keys = []
    for pid, p in plans.items():
        if not (p.get("title") or "").startswith("50週 12/9〜の"):
            continue
        for st in p.get("steps") or []:
            st["instruction"] = _widen_text(st.get("instruction") or "")
            keys.append(st.get("key"))
        scheduler.save_plan(pid, p["title"], p["steps"])
    tasks = await company.list_tasks()
    roots = [t for t in tasks if (t.get("title") or "").startswith("50週 12/9〜の")]
    for t in roots + [t for t in tasks if t.get("key") in keys and t.get("status") not in ("完了", "承認済み")]:
        await company.update_task(t["key"], append_note=WIDEN_NOTE)
    WIDEN_FILE.parent.mkdir(exist_ok=True)
    WIDEN_FILE.write_text(f"plans_steps={len(keys)}\n")
    print(f"50週の作り直しを 12/8 からに広げました(工程 {len(keys)})")
    return {"steps": len(keys)}
