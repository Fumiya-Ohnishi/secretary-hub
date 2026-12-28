"""部署の作業の「完了条件」「引き継ぎメモ」「始める前の点検」(2026-11-23 社長が A・B・C)

Anthropic の記事(Building effective agents / Effective harnesses for long-running agents)と、当社で実際に起きた事から:
- A 完了条件: タスクごとに、成果物の完了条件を JSON の一覧にしておく(data/acceptance/<ref>.json)。
  部署は各項目の passes(合格/未合格)と evidence(確かめた方法・数字)だけを書き換える。項目の削除・書き換えは禁止
  (足すのはよい)。作業のあと秘書ハブが確かめ、未合格・書き換えがあれば完了・承認待ちにしない
  (例: 2026-11-15 T-419 で BGM・効果音の入っていない版が承認まで通った)
- B 引き継ぎメモ: 部署は作業の区切りごとに data/handoff/<ref>.md へ「済んだこと・残り・次にやること」を書く。
  やり直しのときは、秘書ハブがそのメモを渡し、最初からではなく続きからやらせる(時間切れで最初からやり直していた)
- C 始める前の点検: 作業に要る道具(ffmpeg・ffprobe・node)が無ければ作業を始めず、社長に1日1回だけ知らせる
  (2026-11-23 Mac に ffmpeg が無く、動画のまとめで止まった)
"""
import datetime
import json
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional

import company

HUB_DATA = Path(__file__).resolve().parent / "data"
SNAP_DIR = HUB_DATA / "acceptance_snap"       # 作ったときの完了条件の写し(書き換えを見つけるため。git に入らない)
NOTIFIED = HUB_DATA / "preflight_notified.json"

VIDEO_WORDS = ("リール", "動画", "reel", "TikTok", "YouTube", "ショート", "mp4")
CAROUSEL_WORDS = ("カルーセル", "フィード", "carousel", "画像", "表紙", "バナー", "サムネ", "見出し画像")
NOTE_WORDS = ("note", "記事")
POST_WORDS = ("投稿", "承認待ち", "post", "Threads", "X の", "キャプション")


def acc_dir() -> Path:
    return company.COMPANY_DIR / "data" / "acceptance"


def hand_dir() -> Path:
    return company.COMPANY_DIR / "data" / "handoff"


def ref_of(job: dict) -> Optional[str]:
    """タスクごとのファイル名。会議・定例・参考アカウントなどタスクでない作業には作らない"""
    key = job.get("task_key") or ""
    if not key or key.startswith(("meeting:", "routine:", "watch:")):
        return None
    return re.sub(r"[^0-9A-Za-z_-]", "_", key)[:48]


def _has(text: str, words) -> bool:
    return any(w.lower() in text.lower() for w in words)


def _item(i: str, cat: str, desc: str, steps: List[str]) -> dict:
    return {"id": i, "category": cat, "description": desc, "steps": steps, "passes": False, "evidence": ""}


# 2026-12-08: 工程ごとに作る物が違うのに、原稿の工程にも「動画を書き出した」「品質管理の合格」が入り、合格できずに止まっていた(T-958)。
# 部署ごとに、その工程で作らない物の項目を外す。品質管理が別の工程にある作業(qa_step)には「品質管理の合格」を入れない
NO_VIDEO = ("ライティング", "企画", "デザイン", "画像", "SNS運用", "品質管理", "戦略", "分析", "収益化")
NO_IMAGE = ("ライティング", "企画", "映像", "SNS運用", "品質管理", "戦略", "分析", "収益化")
HUB_NA = "秘書ハブ: この工程では作らない"
# 2026-12-08: データ分析部の数え直しが、同じ時間にライティング部が書き直した投稿ファイルを「この作業で作った」と数えられ、
# 「投稿の形」「AI製の表示」が未合格になって、終わった作業が頼み直されていた。投稿ファイルを作らない部署には投稿の項目を当てない
NO_POST = ("分析", "戦略", "人事", "経理")  # 収益化部は有料 note の原稿を作ることがあるので外す
POST_ITEMS = ("format", "ai_label", "magazine", "images", "qa", "image_size")
# 2026-12-09: 有料note班のリサ(調べ)の工程に「投稿ファイルに magazine: を書いた」が付き、調べは終わっていたのに止まった。
# リサ・コーセイ・文蔵は引き継ぎメモ(1_research.md・2_design.md・3_body.md)を作るだけで、投稿ファイルはせつこがまとめる
PAID_PRE_STEPS = ("note-researcher", "note-architect", "note-body-writer")


def _not_for(job: dict, item_id: str, category: str) -> str:
    """この作業に関係のない項目なら、その理由。関係があれば空"""
    dept = job.get("department", "")
    if dept in NO_POST and (item_id in POST_ITEMS or category in ("動画", "画像")):
        return f"投稿ファイル・画像・動画は作る部署の工程で作る({DEPT_JA.get(dept, dept)}は作らない)"
    if item_id in POST_ITEMS and _has(f"{job.get('title', '')} {job.get('instruction', '')}", PAID_PRE_STEPS):
        return "有料note班の調べ・設計・本編の工程は投稿ファイルを作らない(投稿ファイルはせつこの工程でまとめる)"
    if item_id == "qa" and (job.get("qa_step") or dept == "品質管理"):
        return "品質管理部の点検は、この後の別の工程で受ける" if dept != "品質管理" else "品質管理部の作業そのもの"
    if category == "動画" and dept in NO_VIDEO:
        return f"動画は映像部の工程で作る({DEPT_JA.get(dept, dept)}の工程では作らない)"
    if (category == "画像" or item_id == "images") and dept in NO_IMAGE:
        return f"画像はデザイン部の工程で作る({DEPT_JA.get(dept, dept)}の工程では作らない)"
    return ""


DEPT_JA = {"ライティング": "ライティング部", "企画": "企画編集部", "デザイン": "デザイン部", "画像": "画像制作部", "映像": "映像制作部",
           "SNS運用": "SNS運用部", "品質管理": "品質管理部", "戦略": "経営戦略部", "分析": "データ分析部", "収益化": "収益化部"}


OLD_WORDING = ("Edits", "VOICEVOX")  # 2026-12-25 社長 P-155・P-156 でリールは HyperFrames だけになった。前の決まりの説明の印


def _renew_old_wording(job: dict, data: dict, ref: str) -> bool:
    """前の決まり(Edits で仕上げる)で作った一覧の説明を、秘書ハブが今の決まりの説明に入れ替える(写しもそろえるので書き換えには数えない)。
    2026-12-28 社長「古い決まりがハブに残る」: 前の説明のままだと、HyperFrames で作ったリールが Edits の設計図の項目で合格できない"""
    now = {i["id"]: i for i in _all_criteria(job)}
    hit = {}
    for it in data.get("items") or []:
        cur = now.get(it.get("id", ""))
        if cur and any(w in (it.get("description") or "") for w in OLD_WORDING) and cur["description"] != it.get("description"):
            it["description"], it["steps"] = cur["description"], cur["steps"]
            hit[it["id"]] = cur
    if not hit:
        return False
    snap = SNAP_DIR / f"{ref}.json"
    try:
        if snap.exists():
            s = json.loads(snap.read_text(encoding="utf-8"))
            for it in s.get("items") or []:
                if it.get("id") in hit:
                    it["description"], it["steps"] = hit[it["id"]]["description"], hit[it["id"]]["steps"]
            snap.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:
        print("完了条件の写しをそろえられませんでした:", e)
    return True


def default_criteria(job: dict) -> List[dict]:
    """作業の内容から、当社の決まり(playbooks)に沿った完了条件を作る(その工程で作らない物の項目は入れない)"""
    return [i for i in _all_criteria(job) if not _not_for(job, i["id"], i["category"])]


def _all_criteria(job: dict) -> List[dict]:
    text = f"{job.get('title', '')} {job.get('instruction', '')}"
    items = [_item("saved", "共通", "成果物を所定のフォルダに保存した(evidence に保存した場所を書く)",
                   ["保存したファイルの場所を確かめる"])]
    post = _has(text, POST_WORDS + VIDEO_WORDS + CAROUSEL_WORDS + NOTE_WORDS)
    if post:
        items.append(_item("format", "共通", "投稿ファイルが playbooks/post_format.md の形(front matter・status・account など)になっている",
                           ["投稿ファイルを開いて front matter を確かめる"]))
        items.append(_item("ai_label", "共通", "AI で作ったことを隠していない(画像・動画の隅に「AI製」、キャプションにも AI の行)",
                           ["書き出した画像・動画の隅を拡大して見る", "キャプションの AI の行を確かめる"]))
    if _has(text, VIDEO_WORDS):
        items += [
            _item("video_size", "動画", "縦 9:16 で、決まりの大きさで書き出した(HyperFrames の本番は 4K=2160×3840。2K は選べない。playbooks/hyperframes_reel.md §8)", ["ffprobe で幅と高さを測る"]),
            _item("cut_check", "動画", "本番を書き出す前に、カットの検査表 content/output/YYYY-WW/_work/cutcheck_<番号>.md で全カットを決まりの一覧(0秒から動く・2秒止まらない・安全範囲・セナが字や札にかぶらない・1カット1要素・二重の字が無い・何の話か0秒で分かる)の合否で点検し、全部合格してから本番を書き出した(2026-12-09 社長「クリップの検査の質が悪い」。playbooks/hyperframes_reel.md §5)",
                  ["cutcheck の表に全カットの行と、決まった秒のコマ画像の場所があるか確かめる", "不合格の行が残っていないか確かめる"]),
            _item("edits_plan", "動画", "組む前に、設計図 content/drafts/YYYY-WW/<番号>_hf/storyboard.md(カットごとの秒・字と大きさ・字の出方・絵の動き・次への転換・効果音・狙い)を作り、映像ディレクターの合格を受け、組んだあと設計図どおりかを照らし合わせた(2026-12-09 社長「ここにこれを入れて、このアニメーションをつける、と決めてないの？」。playbooks/hyperframes_reel.md §1-3)",
                  ["設計図に全カットの行と、映像ディレクターの合格の行があるか確かめる", "_work/hf_used_<番号>.md に設計図との違いが書いてあるか確かめる"]),
            _item("timing", "動画", "工程ごとの時間の表 content/output/YYYY-WW/_work/timing_<番号>.md を残した(始め・終わり・分。やり直し・待ちも1行ずつ。playbooks/hyperframes_reel.md §1。2026-12-08 社長 A)",
                  ["表の行が工程ごとにあるか確かめる", "書き出しの <出力>_timing.json があれば表に合計を写す"]),
            _item("cross_version", "動画", "セナの Instagram のリールは、HyperFrames の1つの版(フリーの曲)を assets に書き、crosspost: tiktok, youtube にした(P-143・P-155。_igmusic は付けない。段取りおばけのリールは TikTok・YouTube が無いので対象外)",
                  ["assets に動画が1つあり開けるか確かめる", "crosspost の行を確かめる"]),
            _item("voice_ok", "動画", "声の確認(voice_check)が合格した(P-017)", ["voice_check を動かし、終了コード 0 を確かめる"]),
            _item("audio_in", "動画", "BGM・効果音が書き出した最後のファイルに入っている(reel_format §6 の数字を audio_check.md に残した)",
                  ["md5 で _base と完成が違うことを確かめる", "volumedetect で BGM のすき間と効果音の所を測る"]),
            _item("reel_cover", "動画", "リールの表紙(サムネ)をデザイン部が一覧で指が止まる1枚として作り(コマの切り出しで済ませない・P-139)、投稿ファイルに cover_image: <パス> を書いた(playbooks/visual_standard.md「サムネは本気で作る」)",
                  ["表紙の画像のファイルがあるか確かめる", "真ん中 3:4 を切り出して主役の字が読めるか見る"]),
            _item("credits", "動画", "声と BGM のクレジット(「声: AIの合成音声(Qwen3-TTS)」。「音楽：曲名 / 作者（OpenTracks）」)を画面かキャプションに入れた",
                  ["キャプションと画面の文字を確かめる", "BGM はファイルのタグの曲名と一致する(next_bgm.mjs)"]),
        ]
    if _has(text, CAROUSEL_WORDS):
        items.append(_item("image_size", "画像", "画像の寸法が決まりどおり(カルーセルは 1080×1350・10枚以内など)",
                           ["sips か ffprobe で寸法を測る"]))
    if _has(text, NOTE_WORDS):
        items += [
            _item("magazine", "note", "投稿ファイルに magazine:(入れるマガジン。入れないときは「なし」)を書いた", ["front matter を確かめる"]),
            _item("images", "note", "見出し画像と本文の画像がそろい、原稿の【画像】の印と番号が合っている(表は画像にした P-073)",
                  ["【画像】の印の数と画像のファイルを数える"]),
        ]
    if post:
        items.append(_item("qa", "共通", "品質管理部の合格(_check.md に合否票)を受けた", ["_check.md の該当の投稿の行を確かめる"]))
    return items


def prepare(job: dict) -> str:
    """作業を始める前: 完了条件の一覧と引き継ぎメモを用意し、部署への指示文に足す文を返す"""
    ref = ref_of(job)
    if not ref:
        return ""
    ap = acc_dir() / f"{ref}.json"
    hp = hand_dir() / f"{ref}.md"
    rel_a = ap.relative_to(company.COMPANY_DIR)
    rel_h = hp.relative_to(company.COMPANY_DIR)
    try:
        if ap.exists():  # 前に作った一覧で、この工程に関係のない項目は秘書ハブが「対象外」にする(項目は消さない)
            try:
                data = json.loads(ap.read_text(encoding="utf-8"))
                changed = _renew_old_wording(job, data, ref)
                for it in data.get("items") or []:
                    why = _not_for(job, it.get("id", ""), it.get("category", ""))
                    if why and it.get("passes") is not True and it.get("passes") != "対象外":
                        it["passes"], it["evidence"] = "対象外", f"{HUB_NA}({why})"
                        changed = True
                if changed:
                    ap.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception:
                pass
        if not ap.exists():
            ap.parent.mkdir(parents=True, exist_ok=True)
            data = {"task_key": job.get("task_key"), "title": job.get("title", ""),
                    "created": datetime.datetime.now().isoformat(timespec="seconds"),
                    "rule": "部署は passes と evidence だけを書き換える。項目の削除・説明の書き換えは禁止(足すのはよい)",
                    "items": default_criteria(job)}
            ap.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        SNAP_DIR.mkdir(parents=True, exist_ok=True)
        snap = SNAP_DIR / f"{ref}.json"
        if not snap.exists():
            snap.write_text(ap.read_text(encoding="utf-8"), encoding="utf-8")
    except Exception as e:
        return f"\n## 完了条件\n(用意できませんでした: {e})\n"
    memo = ""
    if hp.exists():
        memo = hp.read_text(encoding="utf-8")[-3000:]
    lines = ["", "## 完了条件(必ず守る。2026-11-23 社長)",
             f"- このタスクの完了条件は `{rel_a}`(JSON)。作業の最初に読み、作る物の目標にする",
             "- 各項目は、自分で確かめてから passes を true にし、evidence に確かめた方法と数字(例: ffprobe 1080x1920、audio_check.md の -48dB)を書く。"
             "確かめていない項目を true にしない。作った担当とは別の社員に確かめさせる",
             "- 項目の削除・説明(description・steps)の書き換えは禁止。足りない条件に気づいたら、新しい id で項目を足すのはよい",
             "- **この作業で作らない物の項目**(例: 表づくりの作業の「動画を書き出した」)は、passes を \"対象外\" にして evidence に理由を1行書く。"
             "今回の作業でその種類のファイル(動画・画像・投稿ファイル・note)を作っていなければ、秘書ハブが合格に数える(作っていたら数えない)",
             "- **声の確認(voice_ok)**: voice_check が「要確認」でも、社長が耳で聞いて OK を出した(確認タスクの答え)なら、passes を \"社長の耳で確認\" にし、"
             "evidence に確認タスクの番号(T-xxx)と答えを書く。耳の確認がまだなら、書き出し直さず、すぐ違う行を「## 社長への確認」で聞く(2026-12-08 社長 C: 文字起こしの聞き違いで3回書き出し直していた。直して書き出し直すのは社長が「読み違い」と答えたときだけ)",
             "- 秘書ハブは作業のあとこの一覧を確かめ、未合格の項目や書き換えがあれば、完了・承認待ちにしない(続きをもう一度頼む)",
             "", "## 引き継ぎメモ(必ず書く)",
             f"- 作業の区切りごと(1本できるごと・時間切れになりそうなとき・終わるとき)に `{rel_h}` を上書きする。"
             "中身は「## 済んだこと」「## 残り」「## 次にやること」「## 注意(前の作業で分かった落とし穴)」の4つ。短く具体的に(ファイルの場所を書く)"]
    if memo:
        lines += ["- **前の作業の引き継ぎメモがある。最初からやり直さず、メモの「次にやること」から続ける**。前の成果物が壊れていたら、新しいことを始める前に直す",
                  "", "### 前の作業の引き継ぎメモ(そのまま)", memo.strip()]
    return "\n".join(lines) + "\n"


def verify(job: dict) -> Optional[dict]:
    """作業のあと: 完了条件を確かめる。{"total","passed","failing":[説明],"tampered":[説明]}。一覧が無ければ None"""
    ref = ref_of(job)
    if not ref:
        return None
    ap = acc_dir() / f"{ref}.json"
    if not ap.exists():
        return None
    try:
        cur = json.loads(ap.read_text(encoding="utf-8"))
    except Exception as e:
        return {"total": 0, "passed": 0, "failing": [], "tampered": [f"完了条件のファイルが読めません({e})"]}
    items = cur.get("items") or []
    by_id = {i.get("id"): i for i in items}
    tampered = []
    snap = SNAP_DIR / f"{ref}.json"
    if snap.exists():
        try:
            orig = json.loads(snap.read_text(encoding="utf-8")).get("items") or []
            for o in orig:
                c = by_id.get(o.get("id"))
                if not c:
                    tampered.append(f"{o.get('id')}(項目が消された)")
                elif c.get("description") != o.get("description") or c.get("steps") != o.get("steps"):
                    tampered.append(f"{o.get('id')}(説明が書き換えられた)")
        except Exception:
            pass
    since = _started(job)
    failing = [f"{i.get('id')}: {str(i.get('description', ''))[:40]}" for i in items
               if not item_ok(i, since) and not _not_for(job, i.get("id", ""), i.get("category", ""))]
    return {"total": len(items), "passed": len(items) - len(failing), "failing": failing, "tampered": tampered}


# 2026-12-08: 作業に関係のない条件(表づくりに「動画を 1080×1920 で書き出した」など)で、合格できずに止まり続けていた。
# 部署が passes を「対象外」にして理由を evidence に書き、その種類のファイルを今回の作業で作っていなければ合格に数える
NA_KINDS = {"動画": (".mp4", ".mov", ".reel.json"), "画像": (".png", ".jpg", ".jpeg", ".webp"), "note": ("_note", "note_")}
POST_RE = re.compile(r"content/drafts/\d{4}-\d{2}/\d+[^/]*\.md$")
PRESIDENT_RE = re.compile(r"社長.*T-\d+|T-\d+.*社長")


def _started(job: dict) -> float:
    try:
        return datetime.datetime.fromisoformat(job.get("started", "")).timestamp()
    except Exception:
        return 0.0


def _made_since(kind: str, since: float) -> bool:
    """今回の作業(since 以降)で、その種類のファイルを作った・直したか"""
    if not since:
        return True  # 分からないときは「作った」とみなす(対象外にしない)
    root = company.COMPANY_DIR / "content"
    try:
        for f in root.rglob("*"):
            if not f.is_file() or f.stat().st_mtime < since:
                continue
            rel = str(f.relative_to(company.COMPANY_DIR))
            if kind == "投稿" and POST_RE.search(rel):
                return True
            if any(rel.endswith(x) or x in f.name for x in NA_KINDS.get(kind, ())):
                return True
    except Exception:
        return True
    return False


def item_ok(i: dict, since: float = 0.0) -> bool:
    p = i.get("passes")
    if p is True:
        return True
    ev = str(i.get("evidence") or "")
    if i.get("id") == "saved":
        return False
    # 声の確認: 道具は1文字でも違えば「要確認」(音声認識の聞き違いでも)。社長が耳で聞いて OK にした(確認タスクの番号を書く)なら合格(P-017 の耳の確認)
    if i.get("id") == "voice_ok" and p == "社長の耳で確認" and PRESIDENT_RE.search(ev):
        return True
    # TikTok・YouTube の版: 段取りおばけ(account: sub)のリールは TikTok・YouTube のアカウントが無いので対象外(P-143)
    if i.get("id") == "cross_version" and p == "対象外" and re.search(r"段取りおばけ|account:\s*sub", ev):
        return True
    if p == "対象外" and ev.startswith(HUB_NA):  # 秘書ハブが工程から見て外した項目(作った物で数え直さない)
        return True
    if p == "対象外" and ev.strip():
        cat = i.get("category")
        kind = cat if cat in NA_KINDS else ("投稿" if i.get("id") in ("format", "ai_label", "qa") else None)
        return bool(kind) and not _made_since(kind, since)
    return False


def preflight(job: dict, env: Dict[str, str]) -> List[str]:
    """始める前の点検: この作業に要る道具が無ければ、その名前を返す"""
    text = f"{job.get('title', '')} {job.get('instruction', '')}"
    need = []
    if _has(text, VIDEO_WORDS):
        need += ["ffmpeg", "ffprobe", "node"]
    elif _has(text, CAROUSEL_WORDS):
        need += ["node"]
    path = env.get("PATH", "")
    return [t for t in need if not shutil.which(t, path=path)]


def notify_once(missing: List[str]) -> bool:
    """足りない道具を社長に知らせる(同じ道具は1日1回まで)。社長の手が要るので知らせる対象(P-065)"""
    today = datetime.date.today().isoformat()
    try:
        state = json.loads(NOTIFIED.read_text())
    except Exception:
        state = {}
    new = [m for m in missing if state.get(m) != today]
    if not new:
        return False
    for m in new:
        state[m] = today
    NOTIFIED.parent.mkdir(parents=True, exist_ok=True)
    NOTIFIED.write_text(json.dumps(state))
    try:
        import scheduler
        scheduler.notify("部署の作業を始められません",
                         f"Mac に {'・'.join(new)} が見つからないため、動画・画像の作業を止めています。秘書に「{new[0]} を入れたい」と伝えてください。", "error")
    except Exception:
        pass
    return True
