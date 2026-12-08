"""進行管理: 親タスクの下が全部終わって、社長に見せられる状態になったときだけ報告する(2026-11-15 社長)。

社長の言葉: 「親タスクが完了していないのに作業完了報告が来た。途中経過の報告はいらない。
進行表で全て完了済み・私に見せられる状態になってから完了報告をして。親タスクが完了した際に教えて」

流れ(部署の作業が終わるたび・社長が答えるたび・朝のチェックで呼ぶ):
1. そのタスクの一番上の親(根)をたどる(親タスクの欄)
2. 根の下の子・孫を全部集める(子タスクの欄)
3. 1件でも まだ動いている(未着手・進行中・差し戻し・確認待ち)か、部署の作業が走っていれば、報告しない
   (次の一手に「残り n件」を書くだけ)
4. 全部が 完了・承認済み・承認待ち になったら、根を締めくくる
   - 承認待ち(社長に見てほしい投稿・企画書)が1件でもあれば、根も「承認待ち」。無ければ「完了」
   - 社長に1回だけ知らせる: 何が仕上がったか・見てほしいもの(承認待ち)の一覧
5. 同じ内容で2回知らせない(data/progress_notified.json に、知らせた親と見てほしいものを残す。
   親に新しい子が入って開き直したら記録を消し、もう一度全部終わったときに知らせる)
"""
import json
from pathlib import Path
from typing import Dict, List, Optional

import company

STATE = Path(__file__).resolve().parent / "data" / "progress_notified.json"
OPEN = ("未着手", "進行中", "差し戻し", "確認待ち")


def _load() -> Dict[str, str]:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(d: Dict[str, str]):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def root_of(key: str, by_key: Dict[str, dict]) -> str:
    seen = set()
    while key in by_key and by_key[key].get("parent") and key not in seen:
        seen.add(key)
        nxt = by_key[key]["parent"][0]
        if nxt not in by_key:
            break
        key = nxt
    return key


def descendants(key: str, by_key: Dict[str, dict]) -> List[dict]:
    out, stack, seen = [], list(by_key.get(key, {}).get("children") or []), {key}
    while stack:
        k = stack.pop()
        if k in seen or k not in by_key:
            continue
        seen.add(k)
        out.append(by_key[k])
        stack.extend(by_key[k].get("children") or [])
    return out


def _is_president_step(t: dict) -> bool:
    """社長がする工程(承認・投稿など。確認待ち以外)は、そこまで来たら「社長に見せられる状態」"""
    return t.get("assignee") == "社長" and t.get("status") in ("未着手", "進行中")


def _blocks(t: dict, running: set) -> bool:
    return t["key"] in running or (t.get("status") in OPEN and not _is_president_step(t))


def _running_keys() -> set:
    try:
        import agent
        return {j.get("task_key") for j in agent.job_list() if j.get("status") == "running" and j.get("task_key")}
    except Exception:
        return set()


def _waiting_posts(family) -> list:
    """家族のタスクの備考に書いた「承認待ちの投稿」のうち、まだ承認待ちのもの"""
    import agent
    import content
    out = []
    for t in family:
        note = t.get("note") or ""
        if agent.WAIT_MARK not in note:
            continue
        for f in note.rsplit(agent.WAIT_MARK, 1)[1].split("]")[0].split(","):
            f = f.strip()
            try:
                if f and f not in out and content.parse((company.COMPANY_DIR / f).read_text(encoding="utf-8"))[0].get("status") == "承認待ち":
                    out.append(f)
            except Exception:
                pass
    return [f.rsplit("/", 1)[-1] for f in out]


async def check(key: str, tasks: Optional[List[dict]] = None, notify: bool = True) -> dict:
    """key のタスクが属する親(根)を見て、全部終わっていれば締めくくって社長に知らせる。結果を返す"""
    if not key or key.startswith(("meeting:", "routine:")):
        return {"skipped": True}
    tasks = tasks if tasks is not None else await company.list_tasks()
    by_key = {t["key"]: t for t in tasks}
    if key not in by_key:
        return {"skipped": True}
    root = by_key[root_of(key, by_key)]
    family = [root] + descendants(root["key"], by_key)
    keys = {t["key"] for t in family}
    running = _running_keys() & keys
    # 途中のタスクの締めくくり(下から順に): 差し戻し・進行中のタスクで、下の子が全部終わり作業も走っていなければ完了にする
    # (差し戻しの直しが終わった/社長への確認の答えの続きが終わった工程など。承認待ちのものは子に残る)
    changed = True
    while changed:
        changed = False
        for t in family[1:]:
            if t.get("status") in ("差し戻し", "進行中") and t.get("children") and t["key"] not in running:
                sub = descendants(t["key"], by_key)
                if sub and not any(_blocks(c, running) for c in sub):
                    try:
                        await company.update_task(t["key"], status="完了", next_action="なし(子のタスクで済んだ)",
                                                  append_note="下の子のタスクが全部終わった(秘書が進行表で確認)")
                        t["status"] = "完了"
                        changed = True
                    except Exception:
                        pass
    # 逆算プランの次の工程を、ここで部署に頼む(デザインが終わったら品質管理へ、など)。頼んだらまだ途中
    try:
        import scheduler
        started = await scheduler.advance()
        for st in started:
            k = next((t["key"] for t in family if t.get("id") == st.get("task")), None)
            if k:
                running.add(k)
                by_key[k]["status"] = "進行中"
    except Exception:
        pass
    waiting = [t for t in family[1:] if _blocks(t, set())]
    state = _load()
    # まだ終わっていない: 子・孫に動いているものがある/部署の作業が走っている/根そのものが作業中
    if running or waiting or root.get("status") in ("未着手", "差し戻し", "確認待ち") or (len(family) == 1 and root.get("status") == "進行中"):
        left = len(waiting) + len(running - {t["key"] for t in waiting})
        if state.pop(root["key"], None) is not None:  # 一度締めた親に新しい子(差し戻しの直しなど)が入った
            _save(state)
        if len(family) > 1 and root.get("status") not in ("承認済み",):
            try:
                names = "・".join((t.get("id") or "") for t in waiting[:5])
                reopen = "進行中" if root.get("status") in ("完了", "承認待ち") else None
                await company.update_task(root["key"], status=reopen,
                                          next_action=f"秘書: 子の残り {left}件({names or '作業中'})。全部終わったら社長に報告")
            except Exception:
                pass
        return {"root": root.get("id"), "ready": False, "left": left}
    review = [t for t in family if t.get("status") == "承認待ち" or (t is not root and _is_president_step(t))]
    # 親(まとめ役)そのものは承認待ちにしない。社長が見る中身は子の承認待ちのカードにある(2026-12-07 社長
    # 「確認する要素のない承認カードができる」)。子に承認待ちが残る間は「進行中」+次の一手、全部済んだら「完了」
    # 部署が親そのものの成果物(企画書など)を承認待ちにしたものは、そのまま社長の承認を待つ。
    # 秘書が締めくくりで承認待ちにしただけの親(次の一手が下の決まり文句)は、まとめ役なので外す
    own = root.get("status") == "承認待ち" and not (root.get("next_action") or "").startswith(("社長: 承認待ちの中身を見て承認", "社長: 子の承認待ち"))
    kids = [t for t in review if t is not root]
    new_status = "承認待ち" if own else ("進行中" if kids else "完了")
    review_ids = sorted(t["key"] for t in review)
    told = state.get(root["key"])
    nxt = (root.get("next_action") or "社長: 中身を見て承認") if own else ("社長: 子の承認待ち " + "・".join((t.get("id") or "") for t in kids[:5]) + " を見て承認") if kids else "なし(完了)"
    if len(family) > 1 and root.get("status") != "承認済み" and (root.get("status") != new_status or (root.get("next_action") or "") != nxt):
        try:
            await company.update_task(root["key"], status=new_status if root.get("status") != new_status else None,
                                      next_action=nxt, append_note=None if told is not None else "子のタスクが全部終わり、社長に見せられる状態になった(秘書が進行表で確認)")
        except Exception:
            pass
    if told is not None and not (set(review_ids) - set(told)):
        state[root["key"]] = review_ids
        _save(state)
        return {"root": root.get("id"), "ready": True, "already": True}  # 同じ内容で2回知らせない(承認しただけ等)
    state[root["key"]] = review_ids
    _save(state)
    if notify:
        try:
            import scheduler
            head = f"「{root.get('title', '')}」({root.get('id', '')})が仕上がりました。"
            mine = [t for t in family[1:] if _is_president_step(t)]
            if len(family) > 1:
                head += f"進行表で確認し、子のタスク {len(family) - 1 - len(mine)}件は全部終わっています。"
            if mine:
                head += "あとは社長の番(" + "・".join(t.get("title", "").split(": ")[-1][:20] for t in mine[:3]) + ")です。"
            lines = [head]
            posts = _waiting_posts(family)  # 部署のタスクは完了にして、承認は投稿タブでする(2026-12-08)
            if review:
                lines.append("見てほしいもの: " + "、".join(f"{t.get('id')} {t.get('title', '')[:40]}" for t in review[:6]))
            if posts:
                lines.append(f"投稿タブの承認待ち: {len(posts)}本(" + "、".join(posts[:6]) + ")")
            if not review and not posts:
                lines.append("社長に見ていただくものはありません(結果は作業ログ)。")
            scheduler.notify("仕上がりました", "\n".join(lines), "done")
        except Exception:
            pass
    return {"root": root.get("id"), "ready": True, "status": new_status, "review": [t.get("id") for t in review]}


RECENT_DAYS = 2  # 締まった親は、この日数の間に家族のどれかが動いたものだけ見る(古い親をまとめて報告しない)


async def check_all(tasks: Optional[List[dict]] = None) -> List[dict]:
    """親(子を持つ根のタスク)を全部見る。朝のチェックや見回りから呼ぶ。
    2026-11-20 社長「親タスクが完了しても報告がない」: 社長が先に親を承認した(承認済み)あとで子の確認が終わった、のような
    締まった親も見る(まだ知らせていなければ、仕上がったときに1回知らせる)"""
    import datetime
    tasks = tasks if tasks is not None else await company.list_tasks()
    by_key = {t["key"]: t for t in tasks}
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=RECENT_DAYS)).isoformat()
    told = _load()
    out = []
    for t in tasks:
        if not t.get("children") or t.get("parent"):
            continue
        if t.get("status") in ("完了", "承認済み"):
            fam = [t] + descendants(t["key"], by_key)
            if t["key"] in told or max((f.get("edited") or "") for f in fam) < since:
                continue
        out.append(await check(t["key"], tasks))
    return out


# ---------- 進み具合の札(2026-12-08 社長 B「部署の作業でセナのタスク何も行われてないけど本当に動いてるの？私の目でも確認できていない」) ----------
# 「部署の作業」の欄は、いま走っている作業しか出ない(待ち・止まった・頼み直しの間は消える)。
# 親タスクごとに、開いている子の「いま何をしているか(引き継ぎメモの最新行)・最後に動いた時刻・止まった回数」を常に出す。
STOP_WORDS = ("作業が途中で止まりました", "エラーで止まりました")
RESTART_WORDS = ("再起動で中断",)
STALE_DAYS = 7


def _memo(key: str) -> dict:
    """引き継ぎメモ(data/handoff/<key>.md)の 済んだことの最後の行・次にやることの最初の行・書いた時刻"""
    import datetime
    import re
    ref = re.sub(r"[^0-9A-Za-z_-]", "_", key)[:48]
    p = company.COMPANY_DIR / "data" / "handoff" / f"{ref}.md"
    if not p.exists():
        return {}
    try:
        text = p.read_text(encoding="utf-8")
    except Exception:
        return {}
    sec, done, nxt = "", [], []
    for line in text.splitlines():
        if line.startswith("## "):
            sec = line[3:].strip()
            continue
        s = line.strip()
        if not s.startswith(("- ", "* ")) and not re.match(r"^\d+[.)] ", s):
            continue
        s = re.sub(r"^(- |\* |\d+[.)] )", "", s).strip()
        if sec.startswith("済んだ"):
            done.append(s)
        elif sec.startswith("次に"):
            nxt.append(s)
    at = datetime.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes")
    return {"memo_done": done[-1][:160] if done else "", "memo_next": nxt[0][:160] if nxt else "", "memo_at": at}


def _job_of(key: str, jobs: List[dict]) -> dict:
    for j in jobs:  # 新しい順
        if j.get("task_key") == key:
            st = j.get("status")
            state = "順番待ち" if st == "running" and j.get("waiting") else ("作業中" if st == "running" else "")
            return {"job_state": state, "job_waiting": j.get("waiting", ""),
                    "job_at": (j.get("finished") or j.get("started") or "")[:16],
                    "job_last": ((j.get("log") or [""])[-1] or "")[:160]}
    return {}


async def board() -> dict:
    """開いている子を、一番上の親ごとにまとめる。1週間動いていない親は stale に分ける"""
    import datetime
    try:
        import agent
        jobs = agent.job_list()
    except Exception:
        jobs = []
    tasks = company._last_tasks.get("tasks")
    if tasks is None or not company._last_tasks.get("at") or \
            (datetime.datetime.now() - company._last_tasks["at"]).total_seconds() > 300:
        tasks = (await company.summary())["tasks"]
    by_key = {t["key"]: t for t in tasks}
    running = {j.get("task_key") for j in jobs if j.get("status") == "running"}
    groups: Dict[str, dict] = {}
    for t in tasks:
        if t.get("status") not in OPEN and t["key"] not in running:
            continue
        root = root_of(t["key"], by_key)
        if root == t["key"] and t.get("children"):
            continue  # 親そのものは見出しに出す(子が開いていれば子の行が出る)
        note = t.get("note") or ""
        item = {"key": t["key"], "id": t.get("id", ""), "title": t.get("title", ""), "dept": t.get("assignee", ""),
                "status": t.get("status", ""), "next": t.get("next", ""), "due": t.get("due") or "",
                "edited": (t.get("edited") or "")[:16],
                "stops": sum(note.count(w) for w in STOP_WORDS), "restarts": sum(note.count(w) for w in RESTART_WORDS)}
        item.update(_memo(t["key"]))
        item.update(_job_of(t["key"], jobs))
        if not item.get("job_state") and any(by_key.get(c, {}).get("status") == "確認待ち" for c in t.get("children") or []):
            item["job_state"] = "社長の答え待ち"  # 止まっているのではなく、社長の確認(子)の答えを待っている
        # 最後に動いた時刻: 引き継ぎメモ・作業・Notion の更新のうち一番新しいもの(Notion は UTC なので日本時間に直す)
        ed = item["edited"]
        try:
            ed = (datetime.datetime.fromisoformat(t["edited"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
                  .isoformat(timespec="minutes")) if t.get("edited") else ""
        except Exception:
            pass
        item["moved"] = max(ed, item.get("memo_at", ""), item.get("job_at", ""))
        r = by_key.get(root, t)
        g = groups.setdefault(root, {"key": root, "id": r.get("id", ""), "title": r.get("title", ""), "items": []})
        g["items"].append(item)
    out = []
    now = datetime.datetime.now()
    for g in groups.values():
        g["items"].sort(key=lambda i: (i.get("job_state") not in ("作業中", "順番待ち"), not i.get("job_state"), i.get("due") or "9999"))
        g["moved"] = max(i["moved"] for i in g["items"])
        g["stops"] = sum(i["stops"] for i in g["items"])
        g["active"] = any(i.get("job_state") in ("作業中", "順番待ち") for i in g["items"])
        try:
            g["stale"] = not g["active"] and (now - datetime.datetime.fromisoformat(g["moved"])).days >= STALE_DAYS
        except Exception:
            g["stale"] = False
        out.append(g)
    out = sorted([g for g in out if g["active"]], key=lambda g: g["moved"], reverse=True) + \
        sorted([g for g in out if not g["active"]], key=lambda g: g["moved"], reverse=True)
    return {"groups": [g for g in out if not g["stale"]], "stale": [{k: g[k] for k in ("key", "id", "title", "moved")} for g in out if g["stale"]],
            "at": now.isoformat(timespec="minutes")}
