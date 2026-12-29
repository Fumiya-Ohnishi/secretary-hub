"""タスクの流れの検査(2026-12-08 社長 A「タスクの流れが途切れる・上手く流れない」)。
Notion の代わりに手元の表でタスクを持ち、12/08 に途切れた場面を順に再現して確かめる。

    cd backend && python3 -m tests.test_flow
"""
import asyncio
import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent  # noqa: E402
import company  # noqa: E402
import progress  # noqa: E402
import scheduler  # noqa: E402

TODAY = datetime.date.today()
T = TODAY.isoformat()
T1 = (TODAY + datetime.timedelta(days=1)).isoformat()


class Fake:
    """company のタスクの読み書きを手元の表に置きかえる"""

    def __init__(self):
        self.rows, self.n, self.started, self.notes = {}, 0, [], []

    def add(self, title, assignee, status="未着手", due=T, parent="", note="", id=True):
        self.n += 1
        key = f"k{self.n}"
        self.rows[key] = {"key": key, "id": f"T-{self.n}" if id else "", "title": title, "assignee": assignee,
                          "status": status, "due": due, "note": note, "parent": [parent] if parent else [],
                          "next": "", "answer": "", "edited": datetime.datetime.now(datetime.timezone.utc).isoformat()}
        return key

    def _view(self):
        out = []
        for r in self.rows.values():
            kids = [k for k, c in self.rows.items() if r["key"] in c["parent"]]
            open_kids = [k for k in kids if self.rows[k]["status"] in ("未着手", "進行中", "差し戻し", "確認待ち")]
            out.append({**r, "children": kids, "children_open": len(open_kids)})
        return out

    async def list_tasks(self):
        return self._view()

    async def find_task(self, ref):
        return next((t for t in self._view() if t["key"] == ref or t["id"] == ref), {})

    async def update_task(self, key, status=None, note=None, append_note=None, next_action=None, parent=None, **kw):
        r = self.rows[key]
        if status:
            r["status"] = status
        if note is not None:
            r["note"] = note
        if append_note:
            r["note"] = (r["note"] + " / " if r["note"] else "") + append_note
        if next_action is not None:
            r["next"] = next_action
        if parent is not None:
            r["parent"] = [parent] if parent else []
        return r

    async def create_task(self, title, assignee="秘書", due=None, note="", link="", status="未着手", parent="", next_action="", **kw):
        k = self.add(title, assignee, status, due or "", parent, note)
        return self.rows[k]

    async def summary(self):
        return {"tasks": self._view()}


def install() -> Fake:
    f = Fake()
    for name in ("list_tasks", "find_task", "update_task", "create_task", "summary"):
        setattr(company, name, getattr(f, name))
    agent.jobs.clear()
    agent.start_job = lambda dept, instr, title, task_key=None, **kw: (f.started.append((dept, task_key)) or {"id": f"j{len(f.started)}"})
    scheduler._tools_missing = lambda *a: False
    scheduler._load = lambda *a, **k: {}
    scheduler.notify = lambda title, text, kind="info": f.notes.append(title) or {}
    progress._save = lambda d: None
    progress._load = lambda: {}
    return f


def job(key, dept="映像", status="done", accept_ok=True, asked=None, title="作業", handoffs=None):
    j = {"id": "j", "task_key": key, "department": dept, "status": status, "title": title, "output": "",
         "changed_files": [], "asked_tasks": asked or [], "handoff_tasks": handoffs or []}
    if not accept_ok:
        j["acceptance"] = {"total": 8, "passed": 7, "failing": ["voice_ok: 声の確認"], "tampered": []}
    return j


async def advance(f):
    running = {j["task_key"] for j in agent.jobs.values() if j.get("status") == "running"}
    return await scheduler._advance_trees(f._view(), running, TODAY)


def ok(cond, msg):
    print(("  ✅ " if cond else "  ❌ ") + msg)
    if not cond:
        ok.failed += 1


ok.failed = 0


async def case_answer_wait_not_stop():
    print("1. 社長に確認を出した作業は、見回りでも「止まった」にしない(12/08 20:54 T-1030)")
    f = install()
    p = f.add("リール", "秘書", "進行中")
    w = f.add("126 の映像", "映像", "進行中", parent=p)
    a = f.add("【確認】声の3か所", "社長", "確認待ち", parent=w)
    j = job(w, accept_ok=False, asked=[f.rows[a]["id"]])
    st, note, _ = await agent.settle_status(j, w)
    ok(st == "進行中" and "答え待ち" in note, f"作業の終わり: {st}")
    agent.jobs["x"] = j
    await agent.tidy_tasks()
    ok(f.rows[w]["status"] == "進行中" and "止まりました" not in f.rows[w]["note"], f"見回りのあと: {f.rows[w]['status']}")
    # 社長が答えた → 続き(子)ができて仕上がった。元の作業がもう1つの作業で答えを受けて終わっても止まったにしない
    f.rows[a]["status"] = "完了"
    c = f.add("続き: 126 の映像(社長の回答で続き・T-3)", "映像", "進行中", parent=w)
    st, note, _ = await agent.settle_status(job(w, accept_ok=False), w)
    ok(st == "進行中", f"続きが動いているときの元の作業: {st}({note[:30]})")
    f.rows[c]["status"] = "完了"
    await agent.close_source_of_continuation(await f.find_task(c))
    await progress.check(c, notify=False)
    ok(f.rows[w]["status"] == "完了", f"続きで仕上がったあとの元の作業: {f.rows[w]['status']}")


async def case_no_redo_after_continuation():
    print("2. 続きで仕上がった作業(止まった扱いで未着手のまま)を、もう一度頼まない")
    f = install()
    p = f.add("リール", "秘書", "進行中")
    w = f.add("126 の映像", "映像", "未着手", parent=p, note="作業が途中で止まりました(完了条件が未合格)")
    f.add("【確認】声", "社長", "完了", parent=w)
    f.add("続き: 126 の映像", "映像", "完了", parent=w)
    await advance(f)
    ok(not any(k == w for _, k in f.started), f"頼んだ作業: {f.started}")
    ok(f.rows[w]["status"] == "完了", f"元の作業: {f.rows[w]['status']}")


async def case_parallel_kids():
    print("3. 部署の違う子は同時に、品質管理と「先に終わっていてほしい」子は待つ")
    f = install()
    p = f.add("リール", "秘書", "進行中")
    f.add("企画", "企画", "完了", parent=p)
    d = f.add("表紙", "デザイン", parent=p, id=False)
    f.add("点検", "品質管理", parent=p, id=False)
    v = f.add("126 の映像", "映像", parent=p)
    f.add("127 の映像", "映像", due=T1, parent=p, note="先に終わっていてほしいもの: 126")
    await advance(f)
    got = {k for _, k in f.started}
    ok(got == {d, v}, f"頼んだ: {[f.rows[k]['title'] for k in got]}")


async def case_wait_open_confirm():
    print("4. 社長の確認が開いている子の親は待ち、答えが出たら次へ進む")
    f = install()
    p = f.add("記事", "秘書", "進行中")
    w = f.add("原稿", "ライティング", "未着手", parent=p)
    a = f.add("【確認】題", "社長", "確認待ち", parent=w)
    await advance(f)
    ok(not f.started, f"答え待ちの間に頼んだ: {f.started}")
    f.rows[a]["status"] = "完了"
    await advance(f)
    ok([k for _, k in f.started] == [w], f"答えのあとに頼んだ: {f.started}")


async def case_two_stops():
    print("5. 2回止まった子は頼み直さず、ほかの部署の子は進める")
    f = install()
    p = f.add("リール", "秘書", "進行中")
    v = f.add("映像", "映像", parent=p, note="作業が途中で止まりました / 作業が途中で止まりました")
    d = f.add("表紙", "デザイン", parent=p)
    await advance(f)
    got = [k for _, k in f.started]
    ok(v not in got and d in got, f"頼んだ: {[f.rows[k]['title'] for k in got]}")


async def case_restart_not_stop():
    print("6. 秘書ハブの再起動で中断した作業は「止まった」に数えない")
    f = install()
    w = f.add("映像", "映像", "進行中")
    j = job(w, status="error")
    j["output"] = "秘書ハブの再起動で中断しました"
    st, note, _ = await agent.settle_status(j, w)
    ok(st == "未着手" and "止まりました" not in note, f"{st}: {note[:30]}")


async def case_handoff_own():
    print("7. 自分の部署あての残りを切り出した工程は、出来た分で完了にして次へ")
    f = install()
    p = f.add("リール", "秘書", "進行中")
    w = f.add("映像(2本)", "映像", "進行中", parent=p)
    j = job(w, accept_ok=False, handoffs=[{"id": "T-30", "dept": "映像"}])
    st, note, _ = await agent.settle_status(j, w)
    ok(st == "完了", f"{st}: {note[:30]}")


def case_background_off():
    print("8. 部署の作業では社員を裏で走らせない")
    ok(agent._job_env().get("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS") == "1", "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1")


async def case_done_parent_kids():
    print("9. 先に完了になった親の下に残った子も、期限の順に頼む(期限なしの子は親の期限で)")
    f = install()
    p = f.add("50週 セナの作り直し", "秘書", "完了", due=T)
    a = f.add("110 の材料を録画", "秘書", "未着手", due=T1, parent=p)
    b = f.add("続き: 211・215 の仕上げ", "映像", "未着手", due="", parent=p)
    old = f.add("古い子", "デザイン", "未着手", due="2026-01-01", parent=p)
    await advance(f)
    keys = [k for _, k in f.started]
    ok(b in keys and a in keys, f"頼んだ: {keys}")
    ok(old not in keys, "2週間より古い期限の子は頼まない")
    ok(f.rows[p]["status"] == "進行中", f"親は進行中に戻る: {f.rows[p]['status']}")


async def case_same_dept_skip():
    print("10. 同じ部署の子が2つ並んでも、後ろの別の部署の子は同時に頼む")
    f = install()
    p = f.add("親", "秘書", "進行中")
    a = f.add("録画", "秘書", due=T, parent=p)
    b = f.add("決める", "秘書", due=T, parent=p)
    c = f.add("文を書く", "ライティング", due=T, parent=p)
    await advance(f)
    keys = [k for _, k in f.started]
    ok(a in keys and c in keys and b not in keys, f"頼んだ: {keys}")


def case_guard_drop():
    print("11. 部署が勝手に「出さない・空ける」と書いたら拾う(社長の答えに従った文は拾わない)")
    import decision_guard
    j = {"output": "118 は実演で差が出ず、出さないことにした。\n12/11 21:00 のカルーセルの枠は空ける。\n"
                   "116・119 は社長の答え B で出さない。\n名前は出さない。\n## 社長への確認\n### 12/13 の枠を空けるか\n",
         "changed_files": []}
    c = decision_guard.candidates(j)
    ok(len(c) == 2 and "118" in c[0] and "12/11" in c[1], f"拾った: {c}")


async def case_parent_not_done_with_kids():
    print("12. 子が残っている親は、どこから完了にしようとしても完了にならない")
    import notion
    calls = []

    async def fake_req(method, path, json=None, params=None):
        calls.append((method, json))
        page = {"id": "p1", "properties": {"子の残り": {"formula": {"number": 2}}, "備考": {"rich_text": []}}}
        return page
    orig = notion._req
    notion._req = fake_req
    try:
        await notion.update_task("p1", status="完了")
    finally:
        notion._req = orig
    patch = [j for m, j in calls if m == "PATCH"][0]
    ok(patch["properties"]["ステータス"]["select"]["name"] == "進行中", f"{patch['properties']['ステータス']}")


async def case_waiting_kid_not_block():
    print("13. 答え待ちの子があっても、後ろの関係のない子は頼む(品質管理は待つ)")
    f = install()
    p = f.add("企画会議で決まったこと", "秘書", "進行中")
    w = f.add("リール01の直し", "映像", "進行中", parent=p)
    f.add("続き: リール01の直し", "映像", "未着手", parent=w)
    f.add("【確認】声", "社長", "確認待ち", parent=w)
    b = f.add("本文を書く", "ライティング", parent=p)
    q = f.add("点検", "品質管理", parent=p)
    await advance(f)
    got = [k for _, k in f.started]
    ok(b in got and q not in got and w not in got, f"頼んだ: {[f.rows[k]['title'] for k in got]}")


async def case_rush_first():
    print("14. 【急ぎ】の親の子を、期限の早いほかの子より先に頼む")
    f = install()
    old = (TODAY - datetime.timedelta(days=1)).isoformat()
    p1 = f.add("会議で決まったこと", "秘書", "進行中")
    a = f.add("記録を残す", "企画", due=old, parent=p1)
    p2 = f.add("【急ぎ】今夜のリール", "秘書", "進行中")
    r = f.add("リールを書き出す", "映像", due=T1, parent=p2)
    agent.jobs.update({f"x{i}": {"task_key": f"busy{i}", "status": "running"} for i in range(3)})
    running = {j["task_key"] for j in agent.jobs.values() if j.get("status") == "running"}
    await scheduler._advance_trees(f._view(), running, TODAY)
    got = [k for _, k in f.started]
    ok(got[:1] == [r] and a in got, f"頼んだ順: {[f.rows[k]['title'] for k in got]}")


async def case_reserve_near():
    print("15. 枠が6つ埋まっていたら、公開日の遠い作業は待ち、期限が明日までの子だけ空けておいた2つで頼む")
    f = install()
    far = (TODAY + datetime.timedelta(days=3)).isoformat()
    p1 = f.add("会議で決まったこと", "秘書", "進行中")
    a = f.add("指示書を直す", "人事", due=far, parent=p1)
    p2 = f.add("明日の投稿", "秘書", "進行中")
    r = f.add("本文を書く", "ライティング", due=T1, parent=p2)
    agent.jobs.update({f"x{i}": {"task_key": f"busy{i}", "status": "running"} for i in range(6)})
    running = {j["task_key"] for j in agent.jobs.values() if j.get("status") == "running"}
    await scheduler._advance_trees(f._view(), running, TODAY)
    got = [k for _, k in f.started]
    ok(got == [r], f"頼んだ: {[f.rows[k]['title'] for k in got]}")


async def case_qa_not_block_later():
    print("16. 答え待ちの子の後ろの点検は待つが、さらに後ろの別の投稿の工程は頼む")
    f = install()
    p1 = f.add("会議で決まったこと", "秘書", "進行中")
    w = f.add("リール59を書き出す", "映像", "進行中", due=TODAY.isoformat(), parent=p1)
    q = f.add("59を点検する", "品質管理", due=TODAY.isoformat(), parent=p1)
    r = f.add("【急ぎ】リール36を書き出す", "映像", due=T1, parent=p1)
    await scheduler._advance_trees(f._view(), set(), TODAY)
    got = [k for _, k in f.started]
    ok(got == [r], f"頼んだ: {[f.rows[k]['title'] for k in got]}")


async def main():
    await case_answer_wait_not_stop()
    await case_no_redo_after_continuation()
    await case_parallel_kids()
    await case_wait_open_confirm()
    await case_two_stops()
    await case_restart_not_stop()
    await case_handoff_own()
    case_background_off()
    await case_done_parent_kids()
    await case_same_dept_skip()
    case_guard_drop()
    await case_parent_not_done_with_kids()
    await case_waiting_kid_not_block()
    await case_rush_first()
    await case_reserve_near()
    await case_qa_not_block_later()
    print("全部合格" if not ok.failed else f"不合格 {ok.failed}件")
    return ok.failed


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main()) else 0)
