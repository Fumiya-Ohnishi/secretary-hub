import json
"""週の投稿セット(ai-company/content/drafts/YYYY-WW/)の読み書き。形式は ai-company/playbooks/post_format.md。

承認済み・差し戻し・投稿済みは、社長の操作(秘書ハブのボタンか声の返事)からだけ書き込む。
"""
import datetime
import os
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import company

POST_STATUSES = ["下書き", "承認待ち", "承認済み", "差し戻し", "投稿済み"]
PLATFORM_JA = {"instagram": "Instagram", "x": "X", "threads": "Threads", "note": "note", "tiktok": "TikTok", "youtube": "YouTube"}
WEEK_RE = re.compile(r"^\d{4}-\d{2}$")
RAW_DIR_NAME = "作業用の元ファイル"  # ドライブの週フォルダで、投稿ごと以外の画像・動画をまとめる所(2026-12-08 社長「投稿ごとと同じ階層がごちゃごちゃ」)


def drive_rel(rel: str) -> Path:
    """content/output/ からの相対パス → ドライブ「投稿素材/」の中の相対パス。
    週フォルダの画像・動画は「YYYY-WW/作業用の元ファイル/…」に入れ、週フォルダの直下には「投稿ごと」だけを見せる"""
    parts = Path(rel).parts
    if len(parts) >= 2 and WEEK_RE.match(parts[0]) and parts[1] not in (POST_DIR_NAME, RAW_DIR_NAME):
        return Path(parts[0], RAW_DIR_NAME, *parts[1:])
    return Path(rel)


def drafts_dir() -> Path:
    return company.COMPANY_DIR / "content" / "drafts"


def current_week(offset_weeks: int = 0) -> str:
    y, w, _ = (datetime.date.today() + datetime.timedelta(weeks=offset_weeks)).isocalendar()
    return f"{y}-{w:02d}"


# ---------- front matter(--- で囲んだ key: value)----------
def parse(text: str) -> Tuple[Dict[str, str], str]:
    meta: Dict[str, str] = {}
    body = text
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            for line in text[3:end].strip().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
            body = text[end + 4:].lstrip("\n")
    return meta, body


def dump(meta: Dict[str, str], body: str) -> str:
    head = "\n".join(f"{k}: {v}" for k, v in meta.items())
    return f"---\n{head}\n---\n{body.rstrip()}\n"


def sections(body: str) -> List[dict]:
    """「## 見出し」ごとに分ける"""
    out, cur = [], None
    for line in body.splitlines():
        m = re.match(r"^##\s+(.+)", line)
        if m:
            cur = {"title": m.group(1).strip(), "text": ""}
            out.append(cur)
        elif cur is not None:
            cur["text"] += line + "\n"
        elif line.strip():
            cur = {"title": "", "text": line + "\n"}
            out.append(cur)
    for s in out:
        s["text"] = s["text"].strip()
    return out


# ---------- 読み取り ----------
def account_id(v: str) -> str:
    """投稿ファイルの account: をアカウントの id にそろえる(部署が「note別アカウント」「別アカウント1」のように書いても読めるように)"""
    v = (v or "").strip()
    if not v:
        return "main"
    try:
        sets = company.account_sets()
    except Exception:
        sets = [{"id": "main", "label": "本アカウント"}, {"id": "sub", "label": "別アカウント1"}]
    ids = {x["id"]: x for x in sets}
    if v in ids:
        return v
    for x in sets:
        if v == x.get("label"):
            return x["id"]
    if v in ("本アカウント", "本", "定時AI"):
        return "main"
    m = re.search(r"(\d+)", v)
    if "別" in v or "sub" in v.lower():
        if m:
            for x in sets:
                if x["id"] != "main" and re.search(r"(\d+)", x.get("label", "")) and re.search(r"(\d+)", x["label"]).group(1) == m.group(1):
                    return x["id"]
        return "sub" if "sub" in ids else next((x["id"] for x in sets if x["id"] != "main"), "main")
    return "main"


# 画面の表示を速くする(2026-12-09 社長「データの取得して表示までの時間が当初より遅くなっている」):
# 投稿ファイルの読み取りと、画像・動画があるかの確かめを、しばらく覚えておく。前は表示のたびに約1,300個のファイルを
# Google ドライブの上で1つずつ確かめ、見つからない物はドライブの週フォルダを中まで全部探していた
import time as _time
CACHE_SEC = 60
_post_cache: Dict[str, tuple] = {}
_exists_cache: Dict[str, tuple] = {}
_copy_index: Dict[str, tuple] = {}
_media_dir_cache: Dict[str, tuple] = {}


def clear_caches():
    """投稿ファイルを書き換えた直後など、覚えた物を捨てて読み直させる"""
    _post_cache.clear()
    _exists_cache.clear()
    _copy_index.clear()


def fill_exists(post: dict) -> dict:
    """画像・動画がドライブにあるかを確かめて書き込む。画面で開く投稿だけに使う
    (2026-12-09 社長「対象の週のどのアカウントかで見たら取得する画像減ることない？」。一覧や裏の作業ではドライブを見に行かない)"""
    for m in (post.get("media") or []) + (post.get("media_other") or []):
        m["exists"] = _exists(m["path"])
    if post.get("cover"):
        post["cover"]["exists"] = _exists(post["cover"]["path"])
    return post


def _post(path: Path, check: bool = False) -> dict:
    """投稿ファイルを読む。check=True のときだけ、画像・動画がドライブにあるかも確かめる"""
    post = _post_cached(path)
    return fill_exists(post) if check else post


def _post_cached(path: Path) -> dict:
    try:
        st = path.stat()
        key = str(path)
        hit = _post_cache.get(key)
        if hit and hit[0] == (st.st_mtime_ns, st.st_size) and _time.monotonic() - hit[1] < CACHE_SEC:
            return json.loads(hit[2])
    except OSError:
        return _post_raw(path)
    post = _post_raw(path)
    _post_cache[key] = ((st.st_mtime_ns, st.st_size), _time.monotonic(), json.dumps(post, ensure_ascii=False))
    return post


def _post_raw(path: Path) -> dict:
    meta, body = parse(path.read_text())
    secs = sections(body)
    assets = [a.strip() for a in meta.get("assets", "").split(",") if a.strip()]
    media, cover, cover_note = _media(meta, assets)
    media, media_other = _split_versions(meta.get("platform", ""), media)
    d = {
        "path": str(path.relative_to(company.COMPANY_DIR)),
        "file": path.name,
        "id": meta.get("id", path.stem),
        "platform": meta.get("platform", ""),
        "account": account_id(meta.get("account", "")),  # 2026-11-12: main=本アカウント / sub=別アカウント1 / sub2…
        "platform_ja": PLATFORM_JA.get(meta.get("platform", ""), meta.get("platform", "")),
        "format": meta.get("format", ""),
        "title": meta.get("title", path.stem),
        "scheduled": meta.get("scheduled", ""),
        "status": meta.get("status", "下書き"),
        "posted": meta.get("posted", ""),
        "pr": meta.get("pr", "false").lower() == "true",
        "author": meta.get("author", ""),
        "assets": assets,
        "media": media,
        "media_other": media_other,  # TikTok・YouTube 用の版(Instagram の曲を使っていない方)
        "cover": cover,
        "cover_note": cover_note,
        "sections": secs,
        "caption": next((s["text"] for s in secs if "キャプション" in s["title"]), ""),
        "parts": [],
        "article": _article(meta, secs) if meta.get("platform") == "note" or meta.get("format") == "article" else None,
        "week": path.parent.name,
        "price": meta.get("price", ""),
        "magazine": meta.get("magazine", ""),  # 2026-11-16: 入れる note のマガジン(なし=入れない)
    }
    if d["format"] == "thread" or d["platform"] == "threads":
        d["parts"] = thread_parts(d["caption"], secs)
        if d["parts"]:
            d["caption"] = "\n---\n".join(d["parts"])  # 画面の「本文をコピー」・ドライブのキャプション.txt にも本文が入るように
    if d["platform"] == "note":
        try:
            import magazines
            d["magazine_info"] = magazines.info_for(d["magazine"], d["account"])
        except Exception:
            d["magazine_info"] = []
    d["drive_folder"] = f"投稿素材/{path.parent.name}/{POST_DIR_NAME}/{post_folder_name(d)}"  # 投稿ごとのフォルダ(承認待ち・承認済みのとき作る)
    try:  # どのアカウントの投稿かを画面で見分ける短い名前(2026-11-29 社長)
        d["account_short"] = company.account_short(d["account"])
    except Exception:
        d["account_short"] = d["account"]
    return d


THREAD_HEAD = re.compile(r"投稿目|本投稿|返信|本文")


def _h3_parts(text: str, only_posts: bool = False) -> List[str]:
    """「### 見出し」ごとに分けた本文(見出しの行は外す。最初の ### より前は捨てる)。
    only_posts=True なら、見出しが「1投稿目」「本投稿」「返信」「本文」の物だけ(台本の中の点検メモなどは外す)"""
    parts, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^###\s+(.*)", line)
        if m:
            cur = [] if (not only_posts or THREAD_HEAD.search(m.group(1))) else None
            if cur is not None:
                parts.append(cur)
        elif cur is not None:
            cur.append(line)
    return [t for t in ("\n".join(p).strip() for p in parts) if t]


def _bracket_parts(text: str) -> List[str]:
    """「【1投稿目】」「【2投稿目(…)】」の行ごとに分けた本文"""
    parts, cur = [], None
    for line in text.splitlines():
        if re.match(r"^【[^】]*投稿[^】]*】\s*$", line.strip()):
            cur = []
            parts.append(cur)
        elif cur is not None:
            cur.append(line)
    return [t for t in ("\n".join(p).strip() for p in parts) if t]


def thread_parts(caption: str, secs: List[dict]) -> List[str]:
    """スレッド(X のスレッド・Threads のツリー)の投稿を1つずつに分ける(2026-12-09 社長「本文が出てこない」)。
    ①キャプションが「### 本投稿」「### 返信」で分かれていればそれ ②「【1投稿目】」の行で分かれていればそれ
    ③キャプションが「(Threads は本文=台本の3投稿)」のような案内1行だけなら、台本の「### 1投稿目」「### 本文」…
    ④キャプションが --- で区切られていればそれ"""
    cap = (caption or "").strip()
    if re.search(r"(?m)^###\s+", cap):
        return _h3_parts(cap)
    br = _bracket_parts(cap)
    if br:
        return br
    if not cap or ("\n" not in cap and cap.startswith(("(", "(")) and cap.endswith((")", ")"))):
        script = next((x["text"] for x in secs if x["title"].startswith("台本")), "")
        parts = _h3_parts(script, only_posts=True)
        if parts:
            return parts
    pieces = [t.strip() for t in re.split(r"\n-{3,}\n", cap) if t.strip()]
    return pieces if len(pieces) > 1 else []


# note の記事を「タイトル・本文・ハッシュタグ・社内メモ」に分ける(2026-11-10 社長: どこが記事か分かりにくくコピーしにくい)
INTERNAL_HEADS = ("台本", "社長の投稿メモ", "社長コメント", "社外顧問", "出典", "制作メモ", "事実の確認", "点検")
TAG_HEADS = ("ハッシュタグ", "タグ")


def _tags(meta: Dict[str, str], secs: List[dict]) -> List[str]:
    raw = meta.get("tags", "") or meta.get("hashtags", "")
    sec = next((x for x in secs if x["title"].strip() in TAG_HEADS), None)
    if sec:
        raw += " " + sec["text"]
    tags = [t.strip().lstrip("#＃").strip() for t in re.split(r"[,、\s]+", raw) if t.strip().lstrip("#＃").strip()]
    return list(dict.fromkeys(tags))


def _article(meta: Dict[str, str], secs: List[dict]) -> dict:
    title = meta.get("title", "").strip()
    blocks, internal, memo, started, stopped = [], [], "", False, False
    for x in secs:
        t = x["title"].strip()
        if t in TAG_HEADS:
            continue
        if t.startswith("社長の投稿メモ"):
            memo = x["text"]
            continue
        if not started:
            if "キャプション" in t or t in ("本文", "記事"):
                started = True
                lines = x["text"].splitlines()
                if lines and title and lines[0].strip().rstrip("。") in (title, title.rstrip("。")):
                    lines = lines[1:]  # 1行目の題は「タイトル」に分ける
                text = "\n".join(lines).strip()
                if text:
                    blocks.append({"heading": "", "text": text})
            else:
                internal.append(x)
            continue
        if stopped or any(t.startswith(h) for h in INTERNAL_HEADS):
            stopped = True
            internal.append(x)
            continue
        blocks.append({"heading": t, "text": x["text"]})
    plain = "\n\n".join(((b["heading"] + "\n\n") if b["heading"] else "") + b["text"] for b in blocks).strip()
    return {"title": title, "blocks": blocks, "plain": plain, "chars": len(plain),
            "tags": _tags(meta, secs), "internal": internal, "memo": memo}


IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
VIDEO_EXT = {".mp4", ".mov", ".webm"}


def _exists(rel: str) -> bool:
    hit = _exists_cache.get(rel)
    if hit and _time.monotonic() - hit[0] < CACHE_SEC:
        return hit[1]
    try:
        safe_path(rel)
        ok = True
    except Exception:
        ok = False
    _exists_cache[rel] = (_time.monotonic(), ok)
    return ok


def _media(meta: Dict[str, str], assets: List[str]) -> Tuple[List[dict], Optional[dict], str]:
    """投稿する素材を、投稿する順に並べる。表紙(プロフィールの一覧に出る1枚)も見分ける。
    表紙は front matter の cover_image(パス)か、名前に cover が入った画像。カルーセルで指定が無ければ1枚目"""
    fmt = meta.get("format", "")
    raw_cover = meta.get("cover_image", "").strip() or meta.get("cover", "").strip()
    cover_path = raw_cover if Path(raw_cover).suffix.lower() in IMAGE_EXT else ""
    cover_note = "" if cover_path else meta.get("cover", "").strip()
    if not cover_path:
        cover_path = next((a for a in assets if "cover" in Path(a).stem.lower() and Path(a).suffix.lower() in IMAGE_EXT), "")
    if not cover_path and fmt == "carousel":
        cover_path = next((a for a in assets if Path(a).suffix.lower() in IMAGE_EXT), "")
    items, n = [], 0
    for a in assets:
        ext = Path(a).suffix.lower()
        kind = "video" if ext in VIDEO_EXT else "image" if ext in IMAGE_EXT else "file"
        # リールのカバーは「投稿する素材」ではなく表紙として別に出す
        if fmt == "reel" and a == cover_path and kind == "image":
            continue
        n += 1
        label = f"{n}枚目" if fmt == "carousel" else "動画" if kind == "video" else f"素材{n}"
        items.append({"path": a, "name": Path(a).name, "kind": kind, "label": label,
                      "is_cover": a == cover_path, "exists": None})
    cover = {"path": cover_path, "name": Path(cover_path).name, "exists": None,
             "how": "1枚目として投稿(一覧に出るのはこの1枚)" if fmt == "carousel" else
                    "投稿画面の「カバーを編集」→「カメラロールから追加」で選ぶ" if fmt == "reel" else ""} if cover_path else None
    return items, cover, cover_note


IG_MUSIC_MARK = "_igmusic"  # 前の Edits の作りで Instagram の曲を入れた版の名前の印。2026-12-25 から(P-155・P-156)版は1つで、この印は付けない。前の投稿の読み分けのためだけに残す


def _split_versions(platform: str, media: List[dict]) -> Tuple[List[dict], List[dict]]:
    """リールの動画を、媒体ごとの版に分ける(2026-12-08 社長「インスタなら Edits で作成したインスタ用の動画になっているか」)。
    Instagram の投稿: 投稿する素材は Instagram 用の版(名前に _igmusic)だけ。もう一方(いつもの BGM)は TikTok・YouTube 用として別に返す"""
    vids = [m for m in media if m["kind"] == "video"]
    ig = [m for m in vids if IG_MUSIC_MARK in Path(m["path"]).stem]
    if not ig:
        return media, []
    other = [dict(m, label="動画(TikTok・YouTube 用・いつもの BGM)") for m in vids if m not in ig]
    if platform == "instagram":
        keep = [m for m in media if m["kind"] != "video" or m in ig]
        return [dict(m, label="動画(Instagram 用・Instagram の曲)") if m in ig else m for m in keep], other
    return media, other


def recent_from_week() -> str:
    """画面で見る範囲の最初の週(先月1日の週)。2026-12-09 社長「対象の月とか対象の週だけ見るようにしたら」"""
    today = datetime.date.today()
    first_prev = (today.replace(day=1) - datetime.timedelta(days=1)).replace(day=1)
    y, w, _ = first_prev.isocalendar()
    return f"{y}-{w:02d}"


def list_weeks(all_weeks: bool = False) -> List[dict]:
    """投稿の週の一覧(新しい順)。画面用は先月から先だけ(all_weeks=True で全部。片づけ・マガジン・数字の取り込み用)"""
    d = drafts_dir()
    if not d.exists():
        return []
    weeks = []
    start = "" if all_weeks else recent_from_week()
    for wd in sorted((p for p in d.iterdir() if p.is_dir() and WEEK_RE.match(p.name) and p.name >= start), reverse=True):
        posts = [_post(p) for p in sorted(wd.glob("[0-9]*.md"))]
        meta, _ = parse((wd / "_week.md").read_text()) if (wd / "_week.md").exists() else ({}, "")
        counts: Dict[str, int] = {}
        by_platform: Dict[str, Dict[str, int]] = {}
        by_account: Dict[str, Dict[str, Dict[str, int]]] = {}  # {account: {platform か "all": {状態: 件数}}}
        for p in posts:
            counts[p["status"]] = counts.get(p["status"], 0) + 1
            bp = by_platform.setdefault(p["platform"], {})
            bp[p["status"]] = bp.get(p["status"], 0) + 1
            for key in (p["platform"], "all"):
                ba = by_account.setdefault(p["account"], {}).setdefault(key, {})
                ba[p["status"]] = ba.get(p["status"], 0) + 1
        weeks.append({"week": wd.name, "theme": meta.get("theme", ""), "task": meta.get("task", ""),
                      "count": len(posts), "counts": counts, "by_platform": by_platform, "by_account": by_account})
    return weeks


def get_week(week: str, account: Optional[str] = None, platform: Optional[str] = None) -> dict:
    """1週の投稿。画像・動画がドライブにあるかを確かめるのは、画面で見ているアカウント・媒体の投稿だけ"""
    if not WEEK_RE.match(week):
        raise ValueError("週は YYYY-WW の形で指定してください")
    wd = drafts_dir() / week
    if not wd.exists():
        raise KeyError(f"{week} の投稿セットはまだありません")
    meta, body = parse((wd / "_week.md").read_text()) if (wd / "_week.md").exists() else ({}, "")
    return {"week": week, "theme": meta.get("theme", ""), "task": meta.get("task", ""), "summary": body.strip(),
            "posts": [_week_post(p, account, platform) for p in sorted(wd.glob("[0-9]*.md"))]}


def _week_post(path: Path, account: Optional[str], platform: Optional[str]) -> dict:
    post = _post(path)
    if (not account or post["account"] == account) and (not platform or post["platform"] == platform):
        fill_exists(post)
    return post


MEDIA_EXT = {".png", ".jpg", ".jpeg", ".mp4", ".mov", ".webp", ".gif", ".mp3", ".wav"}


def media_dir() -> Optional[Path]:
    hit = _media_dir_cache.get("v")
    if hit and _time.monotonic() - hit[0] < CACHE_SEC:
        return hit[1]
    v = _media_dir_raw()
    _media_dir_cache["v"] = (_time.monotonic(), v)
    return v


def _media_dir_raw() -> Optional[Path]:
    """完成した画像・動画の置き場所(Google ドライブ)。
    .env の MEDIA_DIR、無ければ Mac の Google ドライブ アプリの同期フォルダ(マイドライブ/AI会社/投稿素材)を探す"""
    env = os.getenv("MEDIA_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    cloud = Path.home() / "Library" / "CloudStorage"
    for drive in sorted(cloud.glob("GoogleDrive-*")) if cloud.is_dir() else []:
        for my in ("マイドライブ", "My Drive"):
            if (drive / my).is_dir():
                return drive / my / "AI会社" / "投稿素材"
    return None


# git から外して Google ドライブ「AI会社/ブランド資料/」に置く、コードでは使わない画像(見本・試作・候補)
ARCHIVE_DIRS = ("brand/samples", "brand/options", "brand/icons", "brand/prototypes")


def _copy_tree(src_root: Path, dst_root: Path, mapper=None, from_week: str = "") -> int:
    """from_week を渡すと、その週から先の週フォルダだけを見る(古い週のドライブを毎回確かめない)"""
    n = 0
    if not src_root.is_dir():
        return 0
    if from_week:
        tops = [d for d in src_root.iterdir() if not (d.is_dir() and WEEK_RE.match(d.name) and d.name < from_week)]
        files = (f for t in tops for f in ([t] if t.is_file() else t.rglob("*")))
    else:
        files = src_root.rglob("*")
    for src in files:
        if src.is_file() and src.suffix.lower() in MEDIA_EXT:
            rel = src.relative_to(src_root)
            dst = dst_root / (mapper(str(rel)) if mapper else rel)
            if dst.exists() and dst.stat().st_size == src.stat().st_size:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            n += 1
    return n


def tidy_drive_weeks() -> int:
    """ドライブの週フォルダの直下にある「投稿ごと」以外のもの(画像・動画・作業フォルダ)を「作業用の元ファイル」へ動かす。動かした数を返す"""
    md = media_dir()
    n = 0
    if not md or not md.is_dir():
        return 0
    start = recent_from_week()  # 先月から先の週だけ(古い週は整理済み)
    for wk in sorted(d for d in md.iterdir() if d.is_dir() and WEEK_RE.match(d.name) and d.name >= start):
        for item in list(wk.iterdir()):
            if item.name in (POST_DIR_NAME, RAW_DIR_NAME) or item.name.startswith("."):
                continue
            dst = wk / RAW_DIR_NAME / item.name
            try:
                if dst.exists():
                    if item.is_file() and dst.is_file() and dst.stat().st_size == item.stat().st_size:
                        item.unlink()  # 同じものが移し先にある
                    elif item.is_dir():
                        for f in list(item.rglob("*")):
                            if f.is_file():
                                t = dst / f.relative_to(item)
                                if not t.exists():
                                    t.parent.mkdir(parents=True, exist_ok=True)
                                    shutil.move(str(f), str(t))
                                    n += 1
                        shutil.rmtree(item, ignore_errors=True) if not any(x.is_file() for x in item.rglob("*")) else None
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(item), str(dst))
                n += 1
            except OSError as e:
                print("ドライブの整理でエラー:", item, e)
    return n


def sync_media() -> int:
    """content/output/ の画像・動画を「AI会社/投稿素材/」へ、見本・試作の画像を「AI会社/ブランド資料/」へ写す
    (同じ大きさのものは飛ばす)。写した数を返す"""
    dst_root = media_dir()
    if not dst_root:
        return 0
    n = _copy_tree(company.COMPANY_DIR / "content" / "output", dst_root, drive_rel, recent_from_week())
    for rel in ARCHIVE_DIRS:
        n += _copy_tree(company.COMPANY_DIR / rel, dst_root.parent / "ブランド資料" / rel.split("/", 1)[1])
    return n


def prune_local_media() -> int:
    """Mac の容量を空けるため、ドライブに写し終わった古い画像・動画を content/output/ から消す。
    消すのは「最後に変えてから LOCAL_MEDIA_KEEP_DAYS 日(既定14日)以上たち」かつ「ドライブに同じ大きさのものがある」ファイルだけ。
    ドライブ側は消さない。.env の LOCAL_MEDIA_KEEP_DAYS=0 で止められる。消した数を返す"""
    try:
        days = int(os.getenv("LOCAL_MEDIA_KEEP_DAYS", "14"))
    except ValueError:
        days = 14
    dst_root = media_dir()
    src_root = company.COMPANY_DIR / "content" / "output"
    if days <= 0 or not dst_root or not dst_root.is_dir() or not src_root.is_dir():
        return 0
    limit = datetime.datetime.now().timestamp() - days * 86400
    n = 0
    for src in sorted(src_root.rglob("*")):
        if not src.is_file() or src.suffix.lower() not in MEDIA_EXT:
            continue
        st = src.stat()
        if st.st_mtime > limit:
            continue
        dst = dst_root / drive_rel(str(src.relative_to(src_root)))
        try:
            if dst.is_file() and dst.stat().st_size == st.st_size:  # ドライブに同じものがあるときだけ
                src.unlink()
                n += 1
        except OSError:
            continue
    for d in sorted((p for p in src_root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            d.rmdir()  # 空になったフォルダだけ消える
        except OSError:
            pass
    return n


# ---------- 投稿ごとのフォルダ(2026-11-16 社長「週のフォルダに全部たまって探しにくい。投稿ごとに分けて、インスタか note か分かるように」) ----------
POST_DIR_NAME = "投稿ごと"
FORMAT_JA = {"reel": "リール", "carousel": "カルーセル", "story": "ストーリーズ", "article": "記事", "post": "投稿",
             "thread": "スレッド", "image": "画像", "video": "動画", "short": "ショート"}
ORGANIZE_STATUSES = ("承認待ち", "承認済み", "投稿予定")


def _safe_name(text: str, n: int = 28) -> str:
    t = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", text or "").strip()
    return t[:n].strip(" (（・、") or "無題"


def _src(rel: str) -> Optional[Path]:
    try:
        return safe_path(rel)
    except Exception:
        return None


def post_folder_name(post: dict) -> str:
    """媒体ごとのフォルダの下に、投稿ごとのフォルダ。
    例: 「Instagram/03_カルーセル_AIに貼る前、どの列消す」「note(段取りおばけ)/34_記事_大掃除の前に見る…」"""
    plat = post.get("platform_ja") or post.get("platform") or "その他"
    acc = "" if post.get("account") == "main" else "(段取りおばけ)" if post.get("account") == "sub" else f"({post.get('account')})"
    num = re.match(r"(\d+)", post["file"])
    fmt = FORMAT_JA.get(post.get("format", ""), post.get("format", "")) or "投稿"
    return f"{plat}{acc}/{num.group(1) if num else ''}_{fmt}_{_safe_name(post.get('title', ''))}"


def organize_posts() -> int:
    """承認待ち・承認済みの投稿ごとに、ドライブの「投稿素材/YYYY-WW/投稿ごと/<媒体>/」の下へフォルダを作り、
    その投稿に使う画像・動画を投稿する順の名前(01_1枚目.png・表紙.jpg・動画.mp4)で写す。キャプションも入れる。
    元の画像(週フォルダ)はそのまま。写した数を返す"""
    root = media_dir()
    if not root or not root.is_dir():
        return 0
    weeks = {current_week(i) for i in (-1, 0, 1)}
    # 前の週のフォルダから今週へ移した投稿(例: 2026-51 のリール07を 12/31 に出す)も写す。公開日が7日前〜14日先のものだけ
    # (2026-12-31 社長「2026-51 のとかがドライブにない」。これまでは先週・今週・来週のフォルダしか見ていなかった)
    today = datetime.date.today()
    near_from, near_to = (today - datetime.timedelta(days=7)).isoformat(), (today + datetime.timedelta(days=14)).isoformat()
    n = 0
    for wd in sorted(p for p in drafts_dir().glob("*") if p.is_dir() and WEEK_RE.match(p.name)):
        used: Dict[str, int] = {}
        posts = []
        for f in sorted(wd.glob("*.md")):
            if f.name.startswith("_"):
                continue
            try:
                posts.append((f, _post(f)))
            except Exception:
                continue
        by_id = {p["id"]: p for _, p in posts}
        for f, post in posts:
            if not f.name[:1].isdigit() or post["status"] not in ORGANIZE_STATUSES:
                continue
            if wd.name not in weeks and not (near_from <= (post.get("scheduled") or "")[:10] <= near_to):
                continue
            name = post_folder_name(post)
            used[name] = used.get(name, 0) + 1
            if used[name] > 1:
                name += f"_{f.stem}"
            n += _organize_one(post, root / wd.name / POST_DIR_NAME / name, _cross_texts(post, by_id))
    return n


CROSS_DIR = "TikTok・YouTube用"
CROSS_SUFFIX = {"-yt": "youtube", "-tt": "tiktok"}  # IG のリールの id に付けた、TikTok・YouTube の投稿ファイルの id(playbooks/youtube.md ⑦)


def _texts(post: dict) -> Dict[str, str]:
    """投稿ごとのフォルダに入れる文字のファイル(名前 → 中身)。
    YouTube は投稿のときにタイトルと説明欄を別々に貼るので、2つに分ける(2026-12-08 社長)"""
    if post.get("article"):
        return {"本文.txt": post["article"]["title"] + "\n\n" + post["article"]["plain"]}
    cap = post.get("caption") or ""
    if post.get("platform") == "youtube":
        return {k: v for k, v in (("タイトル.txt", post.get("title") or ""), ("説明欄.txt", cap)) if v}
    return {"キャプション.txt": cap} if cap else {}


def _cross_texts(post: dict, by_id: Dict[str, dict]) -> Dict[str, str]:
    """Instagram のリールのフォルダの「TikTok・YouTube用」に、TikTok・YouTube の投稿ファイルのタイトル・説明欄・キャプションも入れる
    (2026-12-08 社長「YouTube はタイトルとキャプションが要るので、動画と一緒に文字のファイルも」)"""
    if post.get("platform") != "instagram" or not post.get("media_other"):
        return {}
    out = {}
    for suf, plat in CROSS_SUFFIX.items():
        sib = by_id.get(post["id"] + suf)
        if not sib or sib.get("platform") != plat or sib.get("status") not in ORGANIZE_STATUSES + ("投稿済み",):  # 点検に通った文だけ
            continue
        label = PLATFORM_JA[plat]
        for name, text in _texts(sib).items():
            out[f"{CROSS_DIR}/{label}_{name}"] = text
    # 専用の投稿ファイルが無い(まだ通っていない)媒体は、Instagram の題と本文で代わりに入れる(playbooks/youtube.md ⑦: 題は IG の題・説明欄は IG の本文から)
    if not any(k.startswith(f"{CROSS_DIR}/YouTube_") for k in out):
        out.update({f"{CROSS_DIR}/YouTube_{k}": v for k, v in _texts(dict(post, platform="youtube")).items()})
    if not any(k.startswith(f"{CROSS_DIR}/TikTok_") for k in out):
        out.update({f"{CROSS_DIR}/TikTok_{k}": v for k, v in _texts(dict(post, platform="tiktok")).items()})
    return out


MANIFEST = "_元のファイル.json"  # 投稿ごとのフォルダの中: 写しの名前 → 元の場所・投稿ファイル・投稿日(片づけと画面の見本に使う)


def _organize_one(post: dict, dst_dir: Path, extra_texts: Optional[Dict[str, str]] = None) -> int:
    """1本の投稿の画像・動画とキャプションを「投稿ごと」のフォルダに写す。写した数を返す"""
    want: Dict[str, Path] = {}
    origin: Dict[str, str] = {}
    missing = False
    for i, m in enumerate(post["media"], 1):
        src = _src(m["path"])
        label = re.sub(r"[^0-9A-Za-z\u3040-\u30ff\u4e00-\u9fff]", "", m["label"]) or f"素材{i}"
        if src:
            fname = f"{i:02d}_{label}{src.suffix.lower()}"
            want[fname], origin[fname] = src, m["path"]
        else:
            missing = True
    if post.get("cover") and post["cover"].get("path") and not any(x["is_cover"] for x in post["media"]):
        src = _src(post["cover"]["path"])
        if src:
            want[f"表紙{src.suffix.lower()}"], origin[f"表紙{src.suffix.lower()}"] = src, post["cover"]["path"]
        else:
            missing = True
    for j, m in enumerate(post.get("media_other") or [], 1):  # TikTok・YouTube 用の版は、同じ投稿のフォルダの中の別のフォルダへ
        src = _src(m["path"])
        if src:
            fname = f"{CROSS_DIR}/動画{'' if j == 1 else j}{src.suffix.lower()}"
            want[fname], origin[fname] = src, m["path"]
    texts = {**_texts(post), **(extra_texts or {})}
    if not want and not texts and not dst_dir.exists():
        return 0
    n = 0
    dst_dir.mkdir(parents=True, exist_ok=True)
    for fname, src in want.items():
        dst = dst_dir / fname
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists() and dst.stat().st_size == src.stat().st_size:
            continue
        shutil.copy2(src, dst)
        n += 1
    for tname, text in texts.items():
        tf = dst_dir / tname
        tf.parent.mkdir(parents=True, exist_ok=True)
        if not tf.exists() or tf.read_text(encoding="utf-8") != text:
            tf.write_text(text, encoding="utf-8")
    mf = dst_dir / MANIFEST
    try:
        man = json.loads(mf.read_text(encoding="utf-8")) if mf.exists() else {}
    except Exception:
        man = {}
    files = dict(man.get("files") or {})
    files.update(origin)
    man.update(post=post["path"], posted=post.get("posted") or "", status=post.get("status", ""), files=files)
    mf.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    if not missing:  # 元が消えた(片づけた)ものがあるときは、写しを消さない
        for old in dst_dir.iterdir():  # 投稿の素材が差し替わったら、古いものを消す
            if old.is_file() and old.name not in want and old.suffix != ".txt" and old.name != MANIFEST:
                try:
                    old.unlink()
                except OSError:
                    pass
    return n


# ---------- いらなくなった画像・動画の片づけ(2026-11-15 社長「ドライブにテスト画像が大量にたまる。いらないものは消していって」) ----------
WORK_DIR_RE = re.compile(r"(^_|_check$|_frames?$|_compare$|_test$|_tmp$|^tmp|^test|_old$|^sub$|_work$)", re.I)
TEST_NAME_RE = re.compile(r"(_old|_test|test_|_smoke|_check|_compare|_tmp|_base|_frame|_draft|_sample|_try|_wip|試し|テスト|比較)", re.I)
CLEAN_KEEP_DAYS = 7      # 作業中かもしれないので、最後に変えてから7日は残す
CLEAN_UNUSED_DAYS = 14   # どの投稿にも使われていない画像・動画は、14日たったら片づける(2026-11-29 社長 B。前は30日)
POSTED_KEEP_ORIGINAL_DAYS = 7   # 投稿済みになって7日たった投稿は、週フォルダの元のファイルを消し「投稿ごと」の写しだけ残す
POSTED_KEEP_FOLDER_DAYS = 60    # 投稿から60日たった「投稿ごと」のフォルダも片づける(リール動画も。TikTok・YouTube も同じ日に出すため)
CLEAN_OK_REL = Path("data") / "media_cleanup_ok.json"         # 社長が一覧を見て「消してよい」と言ったら秘書が作る
CLEAN_PREVIEW_REL = Path("data") / "media_cleanup_preview.json"  # 消す予定の一覧(社長の確認用)
CLEAN_LOG = Path(__file__).resolve().parent / "data" / "media_cleanup.json"


def _referenced_names() -> dict:
    """投稿ファイル(content/ の .md・.json)に書かれている画像・動画のファイル名。
    {"": 週フォルダ以外(スタンプなど)の名前, "2026-48": その週の投稿ファイルの名前, …}
    2026-11-29 社長 B: 01.png・main.png のようなよくある名前が、別の週の投稿に書かれているだけで残っていたので、週ごとに見る"""
    names: Dict[str, set] = {"": set()}
    pat = re.compile(r"[\w.\-\u3000-\u9fff]+\.(?:" + "|".join(e.lstrip(".") for e in MEDIA_EXT) + r")", re.I)
    drafts = drafts_dir()
    for f in (company.COMPANY_DIR / "content").rglob("*"):
        # 作業メモ(_check.md・_status.md など「_」で始まるもの)に書かれているだけの画像は、使われているとみなさない
        if f.is_file() and f.suffix in (".md", ".json") and "output" not in f.parts and not f.name.startswith("_"):
            try:
                found = {m.lower() for m in pat.findall(f.read_text(encoding="utf-8", errors="ignore"))}
            except OSError:
                continue
            key = ""
            try:
                rel = f.relative_to(drafts).parts
                if rel and WEEK_RE.match(rel[0]):
                    key = rel[0]
            except ValueError:
                pass
            names.setdefault(key, set()).update(found)
    return names


def _unneeded(path: Path, root: Path, used: dict, now: float) -> bool:
    age = (now - path.stat().st_mtime) / 86400
    if age < CLEAN_KEEP_DAYS:
        return False
    parts = path.relative_to(root).parts
    week = parts[0] if parts and WEEK_RE.match(parts[0]) else ""
    pool = used.get("", set()) | used.get(week, set()) if week else set().union(*used.values())
    name = path.name.lower()
    if name in pool:
        return False
    base = re.sub(r"_cover(\.\w+)$", r".mp4", name)  # 使われている動画の表紙は残す
    if base != name and base in pool:
        return False
    rel_dirs = [d for d in path.relative_to(root).parts[:-1] if d != RAW_DIR_NAME]
    if any(WORK_DIR_RE.search(d) for d in rel_dirs) or TEST_NAME_RE.search(path.stem):
        return "work"                   # 作業用・点検用・テストのもの(どの投稿にも使われていない)
    return "unused" if age >= CLEAN_UNUSED_DAYS else False  # どの投稿にも使われないまま14日たったもの


def _cleanup_ok() -> bool:
    """新しい片づけ(投稿済みの元ファイル・60日たった投稿ごと・使われない14日)は、社長が一覧を見て「消してよい」と言うまで消さない"""
    return (company.COMPANY_DIR / CLEAN_OK_REL).exists()


def _days_since(day: str) -> Optional[float]:
    try:
        return (datetime.date.today() - datetime.date.fromisoformat(day[:10])).days
    except Exception:
        return None


def _posted_plan(root: Optional[Path]) -> Tuple[List[Path], List[Path]]:
    """(消してよい元のファイル, 消してよい「投稿ごと」のフォルダ)。
    投稿済みになって7日たった投稿は、写しを確かめてから元を消す。60日たった投稿は「投稿ごと」も消す(リール動画も。2026-11-29 社長)"""
    originals: List[Path] = []
    folders: List[Path] = []
    if not root:
        return originals, folders
    for post in all_posts(all_weeks=True):
        if post.get("status") != "投稿済み":
            continue
        days = _days_since(post.get("posted") or "")
        if days is None:
            continue
        dst = root / post["week"] / POST_DIR_NAME / post_folder_name(post)
        if days >= POSTED_KEEP_FOLDER_DAYS:
            if dst.is_dir():
                folders.append(dst)
        if days >= POSTED_KEEP_ORIGINAL_DAYS:
            try:
                _organize_one(post, dst)  # 写しが無ければ先に作る(承認してすぐ投稿した投稿など)
            except Exception:
                continue
            for rel in [m["path"] for m in post.get("media") or []] + ([post["cover"]["path"]] if (post.get("cover") or {}).get("path") else []):
                if not rel.startswith("content/output/"):
                    continue
                for cand in (root / drive_rel(rel[len("content/output/"):]), root / rel[len("content/output/"):], company.COMPANY_DIR / rel):
                    if cand.is_file() and POST_DIR_NAME not in cand.parts:
                        copy_ok = any(c.is_file() and c.stat().st_size == cand.stat().st_size for c in dst.glob("*") if c.suffix.lower() == cand.suffix.lower())
                        if copy_ok or days >= POSTED_KEEP_FOLDER_DAYS:
                            originals.append(cand)
    return list(dict.fromkeys(originals)), folders


def _week_month(wk: str) -> str:
    """週の月(その週の木曜がある月)。例 2026-49 → 2026-12"""
    y, w = (int(x) for x in wk.split("-"))
    return (datetime.date.fromisocalendar(y, w, 4)).strftime("%Y-%m")


def _keep_targets() -> Tuple[set, set]:
    """まだ投稿していない投稿(下書き・承認待ち・承認済みなど。投稿済みでも写しの無いもの)が使う画像・動画(content/output/ からの相対)と、その投稿ごとのフォルダ"""
    files, folders = set(), set()
    md = media_dir()
    for post in all_posts(all_weeks=True):
        if post.get("status") == "投稿済み" and md and (md / post["week"] / POST_DIR_NAME / post_folder_name(post)).is_dir():
            continue  # 投稿済みで「投稿ごと」の写しがあるものだけ、元を消してよい(写しが無ければ元を残す)
        for rel in [m["path"] for m in post.get("media") or []] + ([post["cover"]["path"]] if (post.get("cover") or {}).get("path") else []):
            if rel.startswith("content/output/"):
                files.add(rel[len("content/output/"):])
        folders.add(f"{post['week']}/{POST_DIR_NAME}/{post_folder_name(post)}")
    return files, folders


def _cleanup_plan(today: Optional[datetime.date] = None) -> List[Tuple[Path, Path, str]]:
    """消すもの [(ファイル, 基準のフォルダ, 理由)](2026-12-08 社長 A・A)
    - 作業用の元ファイル: その週が終わったら(翌週の月曜から)消す。まだ投稿していない投稿が使う分は残す。Mac の content/output の同じ週の分も消す(ドライブへ写し直さないように)
    - 投稿ごと: 先月の分は残し、先々月の分を消す(例: 2月1日に12月の分)。まだ投稿していない投稿のフォルダは残す
    - いつでも: 作業用・テスト(_work・_test・_check…)で、どの投稿にも使われず7日たったもの(週フォルダ以外も)"""
    today = today or datetime.date.today()
    this_week = "%d-%02d" % today.isocalendar()[:2]
    first = today.replace(day=1)
    last_month = (first - datetime.timedelta(days=1)).strftime("%Y-%m")
    keep_files, keep_folders = _keep_targets()
    used, now = _referenced_names(), datetime.datetime.now().timestamp()
    md = media_dir()
    out_dir = company.COMPANY_DIR / "content" / "output"
    plan: List[Tuple[Path, Path, str]] = []
    for root in [r for r in (md, out_dir) if r and r.is_dir()]:
        for f in sorted(root.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in MEDIA_EXT:
                continue
            parts = f.relative_to(root).parts
            if POST_DIR_NAME in parts:
                continue
            wk = parts[0] if parts and WEEK_RE.match(parts[0]) else ""
            src_rel = "/".join(p for p in parts if p != RAW_DIR_NAME)  # content/output/ からの相対
            if wk and wk < this_week:
                if src_rel not in keep_files:
                    plan.append((f, root, "週が終わった作業用の元ファイル"))
                continue
            try:
                if _unneeded(f, root, used, now) == "work":
                    plan.append((f, root, "作業用・テスト"))
            except OSError:
                continue
    if md and md.is_dir():
        for wk in sorted(d for d in md.iterdir() if d.is_dir() and WEEK_RE.match(d.name)):
            if _week_month(wk.name) >= last_month:
                continue
            for leaf in sorted((wk / POST_DIR_NAME).glob("*/*")) if (wk / POST_DIR_NAME).is_dir() else []:
                if leaf.is_dir() and str(leaf.relative_to(md)) not in keep_folders:
                    plan += [(f, md, "先々月の投稿ごと") for f in sorted(leaf.rglob("*")) if f.is_file()]
    return plan


def cleanup_media(dry_run: bool = False) -> dict:
    """いらない画像・動画を、ドライブと Mac の両方から消す(決まりは _cleanup_plan)。
    ドライブの同期フォルダで消したものは Google ドライブの「ゴミ箱」に入り、30日は戻せる"""
    plan = _cleanup_plan()
    gone, size, why = [], 0, {}
    for f, root, reason in plan:
        try:
            sz = f.stat().st_size
            if not dry_run:
                f.unlink()
        except OSError:
            continue
        size += sz
        why[reason] = why.get(reason, 0) + 1
        gone.append(str(f.relative_to(root)) if root in f.parents else str(f))
    if not dry_run:
        for root in [r for r in (media_dir(), company.COMPANY_DIR / "content" / "output") if r and r.is_dir()]:
            for d in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
                try:
                    for junk in d.glob(".DS_Store"):
                        junk.unlink()
                    d.rmdir()  # 空になったフォルダだけ消える
                except OSError:
                    pass
    result = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "count": len(gone),
              "mb": round(size / 1e6, 1), "files": gone[:500], "dry_run": dry_run, "reasons": why}
    if not dry_run:
        CLEAN_LOG.parent.mkdir(parents=True, exist_ok=True)
        CLEAN_LOG.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def cleanup_media_preview() -> dict:
    """次の片づけで消すものを、フォルダごとの件数で返す(秘書画面で見せる。消さない)"""
    md = media_dir()
    groups: dict = {}
    total = 0
    files = []
    for f, root, reason in _cleanup_plan():
        try:
            sz = f.stat().st_size
        except OSError:
            continue
        name = str(f.relative_to(root))
        files.append(name)
        total += sz
        k = ("ドライブ " if root == md else "Mac ") + "/".join(Path(name).parts[:2]) + f"({reason})"
        g = groups.setdefault(k, {"n": 0, "mb": 0.0})
        g["n"] += 1
        g["mb"] = round(g["mb"] + sz / 1e6, 1)
    prev = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "count": len(files), "mb": round(total / 1e6, 1),
            "how": "平日に1日1回、秘書ハブが消す(2026-12-08 社長: 元ファイルは週明け・投稿ごとは先々月の分)。ドライブのゴミ箱で30日は戻せる",
            "groups": groups, "files": files[:2000]}
    pp = company.COMPANY_DIR / CLEAN_PREVIEW_REL
    pp.parent.mkdir(parents=True, exist_ok=True)
    pp.write_text(json.dumps(prev, ensure_ascii=False, indent=1), encoding="utf-8")
    return prev


def _copy_of(md: Path, rel: str) -> Optional[Path]:
    parts = rel[len("content/output/"):].split("/")
    if not parts or not WEEK_RE.match(parts[0]):
        return None
    # 週ごとに「元のパス → 投稿ごとの写し」の一覧を1回だけ作って覚える(ファイル1つごとにドライブを探さない)
    wk = str(md / parts[0])
    hit = _copy_index.get(wk)
    if not hit or _time.monotonic() - hit[0] >= CACHE_SEC:
        idx: Dict[str, Path] = {}
        for mf in (md / parts[0] / POST_DIR_NAME).glob(f"**/{MANIFEST}"):
            try:
                files = json.loads(mf.read_text(encoding="utf-8")).get("files") or {}
            except Exception:
                continue
            for fname, orig in files.items():
                idx.setdefault(orig, mf.parent / fname)
        hit = (_time.monotonic(), idx)
        _copy_index[wk] = hit
    c = hit[1].get(rel)
    return c if c and c.is_file() else None


def safe_path(rel: str) -> Path:
    """content/ の下のファイルだけを許可する(../ などで外に出さない)"""
    root = (company.COMPANY_DIR / "content").resolve()
    p = (company.COMPANY_DIR / rel).resolve()
    md = media_dir()
    if md and rel.startswith("content/output/"):  # 画像・動画は Google ドライブを先に見る
        for m in ((md / drive_rel(rel[len("content/output/"):])).resolve(), (md / rel[len("content/output/"):]).resolve()):
            if md.resolve() in m.parents and m.is_file():
                return m
    if root != p and root not in p.parents:
        raise PermissionError("content/ の外のファイルは開けません")
    if not p.is_file() and md and rel.startswith("content/output/"):
        c = _copy_of(md, rel)  # 投稿済みで元を片づけたものは「投稿ごと」の写しを見せる(2026-11-29)
        if c:
            return c
    if not p.is_file():
        raise FileNotFoundError(rel)
    return p


# ---------- 社長の判断の書き込み ----------
def _set_status(rel: str, status: str, comment: str = "") -> dict:
    clear_caches()
    path = safe_path(rel)
    if path.suffix != ".md" or not WEEK_RE.match(path.parent.name):
        raise PermissionError("投稿ファイルではありません")
    meta, body = parse(path.read_text())
    meta["status"] = status
    today = datetime.date.today().isoformat()
    if status == "投稿済み":
        meta["posted"] = today
    elif "posted" in meta:  # 間違えて投稿済みにしたのを戻すときは、投稿日も消す
        meta.pop("posted", None)
    if status == "差し戻し":
        body = body.rstrip() + f"\n\n## 社長コメント\n- {today}: {comment or '(理由なし)'}\n"
    path.write_text(dump(meta, body))
    return _post(path, check=True)


async def decide(rel: str, decision: str, comment: str = "") -> dict:
    status = {"approve": "承認済み", "reject": "差し戻し", "posted": "投稿済み", "draft": "下書き", "wait": "承認待ち",
              "unpost": "承認済み"}.get(decision)  # unpost = 間違えて「投稿済み」にしたのを、投稿前(承認済み)に戻す
    if not status:
        raise ValueError("decision は approve / reject / posted / draft / wait / unpost")
    if decision == "unpost" and parse(safe_path(rel).read_text())[0].get("status") != "投稿済み":
        raise ValueError("投稿済みの投稿ではありません")
    post = _set_status(rel, status, comment)
    await sync_week_task(Path(rel).parent.name, comment if decision == "reject" else "")
    return post


async def approve_week(week: str, account: Optional[str] = None) -> dict:
    data = get_week(week)
    n = 0
    for p in data["posts"]:
        if p["status"] == "承認待ち" and (not account or p["account"] == account):
            _set_status(p["path"], "承認済み")
            n += 1
    await sync_week_task(week)
    return {"approved": n, **get_week(week)}


async def sync_week_task(week: str, reject_comment: str = ""):
    """週のタスク(_week.md の task:)を投稿の状態に合わせる。全部承認→承認済み、差し戻しあり→差し戻し"""
    try:
        data = get_week(week)
        if not data["task"]:
            return
        task = await company.find_task(data["task"])
        statuses = [p["status"] for p in data["posts"]]
        today = f"{datetime.date.today():%m/%d}"
        if reject_comment:
            await company.update_task(task["key"], status="差し戻し", append_note=f"{today} 投稿の差し戻し:{reject_comment}")
        elif statuses and all(s == "投稿済み" for s in statuses) and task["status"] != "完了":
            await company.update_task(task["key"], status="完了", append_note=f"{today} 投稿セットを全部投稿済み(秘書が完了と判定)")
        elif statuses and all(s in ("承認済み", "投稿済み") for s in statuses) and task["status"] not in ("承認済み", "完了"):
            await company.update_task(task["key"], status="承認済み", append_note=f"{today} 社長が秘書ハブで投稿セットを承認")
        elif "承認待ち" in statuses and task["status"] in ("未着手", "進行中", "差し戻し"):
            await company.update_task(task["key"], status="承認待ち", append_note=f"{today} 投稿セットが承認待ちになりました")
    except Exception:
        pass


def summary_text() -> str:
    weeks = list_weeks()[:3]
    if not weeks:
        return "- 投稿セット: まだありません(content/drafts/YYYY-WW/)"
    lines = ["- 投稿セット:"]
    for w in weeks:
        c = "・".join(f"{k}{v}" for k, v in w["counts"].items()) or "0件"
        lines.append(f"  - {w['week']} テーマ「{w['theme'] or '未定'}」: {c}")
    return "\n".join(lines)


# ---------- 投稿アシスタント・カレンダー ----------
def all_posts(all_weeks: bool = False) -> List[dict]:
    """投稿の一覧。画面用は先月から先の週だけ(all_weeks=True で全部)"""
    out = []
    for w in list_weeks(all_weeks):
        try:
            for p in get_week(w["week"])["posts"]:
                out.append({**p, "week": w["week"], "theme": w["theme"]})
        except Exception:
            pass
    return out


def to_post() -> List[dict]:
    """承認済みでまだ投稿していないもの(予定日の早い順)"""
    posts = [fill_exists(p) for p in all_posts() if p["status"] == "承認済み"]
    return sorted(posts, key=lambda p: (p["scheduled"] or "9999"))


def set_scheduled(rel: str, date: str) -> dict:
    """投稿予定日を変える(時刻はそのまま)。社長がカレンダーで動かしたとき"""
    datetime.date.fromisoformat(date)
    path = safe_path(rel)
    if path.suffix != ".md" or not WEEK_RE.match(path.parent.name):
        raise PermissionError("投稿ファイルではありません")
    meta, body = parse(path.read_text())
    old = meta.get("scheduled", "")
    time_part = old[10:].strip() if len(old) > 10 else ""
    meta["scheduled"] = f"{date} {time_part}".strip()
    path.write_text(dump(meta, body))
    return _post(path)


# ---------- リールの動画の点検(2026-12-08 社長「Instagram 用の動画が無い・見つからないリールは、下書きに戻して映像部に直させる」) ----------
REEL_GUARD_FROM = "2026-12-08"  # Edits で2つの版を作るようにした日。これより前の予定のリールは見ない
REEL_GUARD_FILE = Path(__file__).resolve().parent / "data" / "reel_guard.json"  # 下書きに戻して、まだ映像部に頼んでいない投稿


def reel_video_problem(post: dict) -> str:
    """Instagram のリールで、投稿する動画が無い・見つからないなら、その理由。問題が無ければ空。
    2026-12-25 社長 P-155・P-156: リールは HyperFrames の1つの版で作る(_igmusic の版は作らない)。
    _igmusic の版(前の Edits の作り)があればそれを見て、無ければ assets の動画を見る"""
    if post.get("platform") != "instagram" or post.get("format") != "reel":
        return ""
    vids = [m for m in post.get("media") or [] if m["kind"] == "video"]
    if not vids:
        return "動画が assets にありません"
    ig = [m for m in vids if IG_MUSIC_MARK in Path(m["path"]).stem] or vids
    gone = [m["name"] for m in ig if not m.get("exists")]
    return f"動画のファイルが見つかりません: {'・'.join(gone)}" if gone else ""


def guard_reels(files: Optional[List[str]] = None) -> List[dict]:
    """承認待ちのリールの動画を確かめ、問題があれば下書きに戻して理由を書く(品質管理に通さない)。戻した投稿を返し、REEL_GUARD_FILE に積む
    files を渡すとそれだけ、無ければ先週〜来週の全部を見る"""
    if files is None:
        weeks = {current_week(i) for i in (-1, 0, 1)}
        files = [str(p.relative_to(company.COMPANY_DIR)) for w in weeks for p in sorted((drafts_dir() / w).glob("[0-9]*.md"))]
    out = []
    for rel in files:
        try:
            path = company.COMPANY_DIR / rel
            if not path.is_file() or "status: 承認待ち" not in path.read_text(encoding="utf-8")[:600]:
                continue
            post = _post(path, check=True)
            if (post["scheduled"] or "")[:10] < REEL_GUARD_FROM:
                continue
            why = reel_video_problem(post)
            if not why:
                continue
            meta, body = parse(path.read_text())
            meta["status"] = "下書き"
            body = body.rstrip() + f"\n\n## 秘書の点検({datetime.date.today():%m/%d})\n- 承認待ちから下書きに戻しました: {why}。映像部が直してから、品質管理部が点検し直す\n"
            path.write_text(dump(meta, body))
            out.append({"path": rel, "week": path.parent.name, "file": path.name, "title": post["title"][:40], "why": why})
        except Exception as e:
            print("リールの動画の点検に失敗:", rel, e)
    if out:
        try:
            pend = json.loads(REEL_GUARD_FILE.read_text(encoding="utf-8")) if REEL_GUARD_FILE.exists() else []
        except Exception:
            pend = []
        pend += [o for o in out if o["path"] not in {p["path"] for p in pend}]
        REEL_GUARD_FILE.parent.mkdir(exist_ok=True)
        REEL_GUARD_FILE.write_text(json.dumps(pend, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


async def request_reel_fixes() -> int:
    """下書きに戻したリールを、映像部のタスクにする(その投稿の工程の親の子に)。頼めた数を返す。Notion に届かなければ次の回にやり直す"""
    if not REEL_GUARD_FILE.exists():
        return 0
    try:
        pend = json.loads(REEL_GUARD_FILE.read_text(encoding="utf-8"))
    except Exception:
        return 0
    if not pend:
        return 0
    tasks = await company.list_tasks()
    left, n = [], 0
    for p in pend:
        title = f"{p['week']} {p['file']} のリール動画を直す"
        try:
            if any(t.get("title") == title and t.get("status") not in ("完了", "承認済み") for t in tasks):
                continue  # もう頼んである
            parent = next((t["key"] for t in tasks if "投稿づくり(" in (t.get("title") or "") and p["path"] in (t.get("note") or "")
                           and t.get("status") not in ("完了", "承認済み")), "")
            if not parent:  # 工程の親が見つからないときは、直しの親を作る(映像→品質管理の順に1つずつ頼むため)
                parent = (await company.create_task(f"{p['week']} {p['file']} のリールを承認待ちに戻す", "秘書", datetime.date.today().isoformat(),
                                                    status="進行中", note=f"{p['path']} を下書きに戻した: {p['why']}",
                                                    next_action="秘書: 映像部→品質管理部の順に頼む"))["key"]
            await company.create_task(
                title, "映像", datetime.date.today().isoformat(), parent=parent,
                note=(f"{p['path']}({p['title']})を承認待ちから下書きに戻しました: {p['why']}。"
                      "playbooks/hyperframes_reel.md の手順で動画を書き出し(P-155・P-156。版は1つ・_igmusic は付けない)、"
                      "content/output/<週>/ に置いて投稿ファイルの assets に書く。状態は下書きのまま(次に品質管理部が点検し直す)"),
                next_action="映像: 動画を書き出して assets に書く")
            await company.create_task(  # 映像部の直しが終わったら、秘書が品質管理部に頼む(同じ親の次の子)
                f"{p['week']} {p['file']} のリールを点検し直す(動画を直したあと)", "品質管理", datetime.date.today().isoformat(), parent=parent,
                note=f"{p['path']}({p['title']})。映像部が動画を直したあとに点検する。動画が assets にあり開けること・ほかの点検。合格なら承認待ちに",
                next_action="品質管理: 映像部の直しが終わったら秘書が頼む")
            n += 1
        except Exception as e:
            print("リールの直しを頼めませんでした:", p["path"], e)
            left.append(p)
    REEL_GUARD_FILE.write_text(json.dumps(left, ensure_ascii=False, indent=1), encoding="utf-8")
    return n

