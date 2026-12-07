"""一度だけ: 止まっていた作業の片づけ(2026-12-08 社長 A「12/7 以降の分だけ再開し、古い分は完了で締める」)

止まった原因(再起動での中断・作業に関係のない完了条件・声の確認の厳しさ)は agent.py・workcheck.py で直した。
- 11/23〜12/04 に止まった古い作業(CLOSE): 再開せず「完了」で締める(もう出した・作り直した投稿の分が多いため)
- 12/07 以降に止まった作業: 止まった回数の印を消して「未着手」に戻し、秘書ハブがいつもの順番で頼み直す(引き継ぎメモから続ける)
"""
from pathlib import Path

import company

DONE_FILE = Path(__file__).resolve().parent / "data" / "unstick_2026-12-08.done"
MARK = "作業が途中で止まりました"
CLOSE = {"T-705", "T-716", "T-725", "T-737", "T-742", "T-747", "T-751", "T-752", "T-753", "T-755", "T-756", "T-758",
         "T-762", "T-806", "T-809", "T-812", "T-814", "T-816", "T-819", "T-821", "T-823", "T-824", "T-826", "T-828", "T-836"}


async def run_once() -> dict:
    if DONE_FILE.exists():
        return {"skipped": True}
    tasks = await company.list_tasks()
    closed, reopened = [], []
    for t in tasks:
        if t.get("status") not in ("未着手", "進行中") or MARK not in (t.get("note") or ""):
            continue
        try:
            if t.get("id") in CLOSE:
                await company.update_task(t["key"], status="完了", next_action="なし(古い止まった作業を締めた)",
                                          append_note="12/08 社長 A: 11/23〜12/04 に止まった作業は再開せず完了で締めた")
                closed.append(t.get("id"))
            else:
                note = (t.get("note") or "").replace(MARK, "作業が止まっていた")
                await company.update_task(t["key"], status="未着手", note=note + " / 12/08 社長 A: 止まった原因を直したので再開(引き継ぎメモから続ける)",
                                          next_action="秘書: 部署に続きを頼む(引き継ぎメモから)")
                reopened.append(t.get("id"))
        except Exception as e:
            print("止まった作業の片づけでエラー:", t.get("id"), e)
    DONE_FILE.parent.mkdir(exist_ok=True)
    DONE_FILE.write_text(f"closed={closed}\nreopened={reopened}\n")
    print(f"止まっていた作業: 完了で締めた {len(closed)}件・再開 {len(reopened)}件")
    return {"closed": closed, "reopened": reopened}


DONE_FILE2 = Path(__file__).resolve().parent / "data" / "unstick_acceptance_2026-12-08.done"


async def run_once_acceptance() -> dict:
    """一度だけ(2026-12-08 夜): 工程に関係のない完了条件(原稿の工程の「動画の大きさ」「品質管理の合格」など)で止まった作業を再開する。
    原因は workcheck.py で直した(関係のない項目は秘書ハブが「対象外」にする)。止まった回数の印を消して「未着手」に戻す"""
    if DONE_FILE2.exists():
        return {"skipped": True}
    tasks = await company.list_tasks()
    reopened = []
    for t in tasks:
        note = t.get("note") or ""
        if t.get("status") not in ("未着手", "進行中") or "完了条件が未合格" not in note or MARK not in note:
            continue
        try:
            await company.update_task(t["key"], status="未着手", note=note.replace(MARK, "作業が止まっていた")
                                      + " / 12/08 秘書: 工程に関係のない完了条件で止まっていたのを直したので再開(引き継ぎメモから続ける)",
                                      next_action="秘書: 部署に続きを頼む(引き継ぎメモから)")
            reopened.append(t.get("id"))
        except Exception as e:
            print("止まった作業の再開でエラー:", t.get("id"), e)
            return {"error": str(e), "reopened": reopened}  # Notion に届かないときは印を付けず、次の起動でやり直す
    DONE_FILE2.parent.mkdir(exist_ok=True)
    DONE_FILE2.write_text(f"reopened={reopened}\n")
    print(f"完了条件で止まっていた作業を再開: {len(reopened)}件 {reopened}")
    return {"reopened": reopened}
