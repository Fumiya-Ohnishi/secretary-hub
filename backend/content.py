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


def _post(path: Path) -> dict:
    meta, body = parse(path.read_text())
    secs = sections(body)
    assets = [a.strip() for a in meta.get("assets", "").split(",") if a.strip()]
    media, cover, cover_note = _media(meta, assets)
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
        "cover": cover,
        "cover_note": cover_note,
        "sections": secs,
        "caption": next((s["text"] for s in secs if "キャプション" in s["title"]), ""),
        "article": _article(meta, secs) if meta.get("platform") == "note" or meta.get("format") == "article" else None,
        "week": path.parent.name,
        "price": meta.get("price", ""),
        "magazine": meta.get("magazine", ""),  # 2026-11-16: 入れる note のマガジン(なし=入れない)
    }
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
    try:
        safe_path(rel)
        return True
    except Exception:
        return False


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
                      "is_cover": a == cover_path, "exists": _exists(a)})
    cover = {"path": cover_path, "name": Path(cover_path).name, "exists": _exists(cover_path),
             "how": "1枚目として投稿(一覧に出るのはこの1枚)" if fmt == "carousel" else
                    "投稿画面の「カバーを編集」→「カメラロールから追加」で選ぶ" if fmt == "reel" else ""} if cover_path else None
    return items, cover, cover_note


def list_weeks() -> List[dict]:
    d = drafts_dir()
    if not d.exists():
        return []
    weeks = []
    for wd in sorted((p for p in d.iterdir() if p.is_dir() and WEEK_RE.match(p.name)), reverse=True):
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


def get_week(week: str) -> dict:
    if not WEEK_RE.match(week):
        raise ValueError("週は YYYY-WW の形で指定してください")
    wd = drafts_dir() / week
    if not wd.exists():
        raise KeyError(f"{week} の投稿セットはまだありません")
    meta, body = parse((wd / "_week.md").read_text()) if (wd / "_week.md").exists() else ({}, "")
    return {"week": week, "theme": meta.get("theme", ""), "task": meta.get("task", ""), "summary": body.strip(),
            "posts": [_post(p) for p in sorted(wd.glob("[0-9]*.md"))]}


MEDIA_EXT = {".png", ".jpg", ".jpeg", ".mp4", ".mov", ".webp", ".gif", ".mp3", ".wav"}


def media_dir() -> Optional[Path]:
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


def _copy_tree(src_root: Path, dst_root: Path) -> int:
    n = 0
    if not src_root.is_dir():
        return 0
    for src in src_root.rglob("*"):
        if src.is_file() and src.suffix.lower() in MEDIA_EXT:
            dst = dst_root / src.relative_to(src_root)
            if dst.exists() and dst.stat().st_size == src.stat().st_size:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            n += 1
    return n


def sync_media() -> int:
    """content/output/ の画像・動画を「AI会社/投稿素材/」へ、見本・試作の画像を「AI会社/ブランド資料/」へ写す
    (同じ大きさのものは飛ばす)。写した数を返す"""
    dst_root = media_dir()
    if not dst_root:
        return 0
    n = _copy_tree(company.COMPANY_DIR / "content" / "output", dst_root)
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
        dst = dst_root / src.relative_to(src_root)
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
    n = 0
    for wd in sorted(p for p in drafts_dir().glob("*") if p.is_dir() and p.name in weeks):
        used: Dict[str, int] = {}
        for f in sorted(wd.glob("[0-9]*.md")):
            try:
                post = _post(f)
            except Exception:
                continue
            if post["status"] not in ORGANIZE_STATUSES:
                continue
            name = post_folder_name(post)
            used[name] = used.get(name, 0) + 1
            if used[name] > 1:
                name += f"_{f.stem}"
            dst_dir = root / wd.name / POST_DIR_NAME / name
            want: Dict[str, Path] = {}
            for i, m in enumerate(post["media"], 1):
                src = _src(m["path"])
                if src:
                    label = re.sub(r"[^0-9A-Za-z\u3040-\u30ff\u4e00-\u9fff]", "", m["label"]) or f"素材{i}"
                    want[f"{i:02d}_{label}{src.suffix.lower()}"] = src
            if post.get("cover") and post["cover"].get("path") and not any(x["is_cover"] for x in post["media"]):
                src = _src(post["cover"]["path"])
                if src:
                    want[f"表紙{src.suffix.lower()}"] = src
            text = post.get("caption") or ""
            if post.get("article"):
                text = post["article"]["title"] + "\n\n" + post["article"]["plain"]
            if not want and not text:
                continue
            dst_dir.mkdir(parents=True, exist_ok=True)
            for fname, src in want.items():
                dst = dst_dir / fname
                if dst.exists() and dst.stat().st_size == src.stat().st_size:
                    continue
                shutil.copy2(src, dst)
                n += 1
            if text:
                tf = dst_dir / ("本文.txt" if post.get("article") else "キャプション.txt")
                if not tf.exists() or tf.read_text(encoding="utf-8") != text:
                    tf.write_text(text, encoding="utf-8")
            for old in dst_dir.iterdir():  # 投稿の素材が差し替わったら、古いものを消す
                if old.is_file() and old.name not in want and old.suffix != ".txt":
                    try:
                        old.unlink()
                    except OSError:
                        pass
    return n


# ---------- いらなくなった画像・動画の片づけ(2026-11-15 社長「ドライブにテスト画像が大量にたまる。いらないものは消していって」) ----------
WORK_DIR_RE = re.compile(r"(^_|_check$|_frames?$|_compare$|_test$|_tmp$|^tmp|^test|_old$|^sub$|_work$)", re.I)
TEST_NAME_RE = re.compile(r"(_old|_test|test_|_smoke|_check|_compare|_tmp|_base|_frame|_draft|_sample|_try|_wip|試し|テスト|比較)", re.I)
CLEAN_KEEP_DAYS = 7      # 作業中かもしれないので、最後に変えてから7日は残す
CLEAN_UNUSED_DAYS = 30   # どの投稿にも使われていない画像・動画は、30日たったら片づける
CLEAN_LOG = Path(__file__).resolve().parent / "data" / "media_cleanup.json"


def _referenced_names() -> set:
    """投稿ファイル(content/ の .md・.json)に書かれている画像・動画のファイル名"""
    names = set()
    pat = re.compile(r"[\w.\-\u3000-\u9fff]+\.(?:" + "|".join(e.lstrip(".") for e in MEDIA_EXT) + r")", re.I)
    for f in (company.COMPANY_DIR / "content").rglob("*"):
        # 作業メモ(_check.md・_status.md など「_」で始まるもの)に書かれているだけの画像は、使われているとみなさない
        if f.is_file() and f.suffix in (".md", ".json") and "output" not in f.parts and not f.name.startswith("_"):
            try:
                names.update(m.lower() for m in pat.findall(f.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                pass
    return names


def _unneeded(path: Path, root: Path, used: set, now: float) -> bool:
    age = (now - path.stat().st_mtime) / 86400
    if age < CLEAN_KEEP_DAYS:
        return False
    name = path.name.lower()
    if name in used:
        return False
    base = re.sub(r"_cover(\.\w+)$", r".mp4", name)  # 使われている動画の表紙は残す
    if base != name and base in used:
        return False
    rel_dirs = path.relative_to(root).parts[:-1]
    if any(WORK_DIR_RE.search(d) for d in rel_dirs) or TEST_NAME_RE.search(path.stem):
        return True                     # 作業用・点検用・テストのもの(どの投稿にも使われていない)
    return age >= CLEAN_UNUSED_DAYS     # どの投稿にも使われないまま30日たったもの


def cleanup_media(dry_run: bool = False) -> dict:
    """どの投稿にも使われていない作業用・テストの画像・動画を、ドライブと Mac の両方から消す。
    ドライブの同期フォルダで消したものは Google ドライブの「ゴミ箱」に入り、30日は戻せる。
    ブランド資料(AI会社/ブランド資料)と、投稿ファイルに書かれているもの・7日以内に変えたものは消さない"""
    used, now = _referenced_names(), datetime.datetime.now().timestamp()
    roots = [r for r in (media_dir(), company.COMPANY_DIR / "content" / "output") if r and r.is_dir()]
    gone, size = [], 0
    for root in roots:
        for f in sorted(root.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in MEDIA_EXT or POST_DIR_NAME in f.relative_to(root).parts:
                continue  # 投稿ごとのフォルダ(写し)は片づけない
            try:
                if _unneeded(f, root, used, now):
                    size += f.stat().st_size
                    gone.append(str(f.relative_to(root)))
                    if not dry_run:
                        f.unlink()
            except OSError:
                continue
        if not dry_run:
            for d in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
                try:
                    d.rmdir()  # 空になったフォルダだけ消える
                except OSError:
                    pass
    result = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "count": len(gone),
              "mb": round(size / 1e6, 1), "files": gone[:500], "dry_run": dry_run}
    if not dry_run:
        CLEAN_LOG.parent.mkdir(parents=True, exist_ok=True)
        CLEAN_LOG.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


def safe_path(rel: str) -> Path:
    """content/ の下のファイルだけを許可する(../ などで外に出さない)"""
    root = (company.COMPANY_DIR / "content").resolve()
    p = (company.COMPANY_DIR / rel).resolve()
    md = media_dir()
    if md and rel.startswith("content/output/"):  # 画像・動画は Google ドライブを先に見る
        m = (md / rel[len("content/output/"):]).resolve()
        if md.resolve() in m.parents and m.is_file():
            return m
    if root != p and root not in p.parents:
        raise PermissionError("content/ の外のファイルは開けません")
    if not p.is_file():
        raise FileNotFoundError(rel)
    return p


# ---------- 社長の判断の書き込み ----------
def _set_status(rel: str, status: str, comment: str = "") -> dict:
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
    return _post(path)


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
def all_posts() -> List[dict]:
    out = []
    for w in list_weeks():
        try:
            for p in get_week(w["week"])["posts"]:
                out.append({**p, "week": w["week"], "theme": w["theme"]})
        except Exception:
            pass
    return out


def to_post() -> List[dict]:
    """承認済みでまだ投稿していないもの(予定日の早い順)"""
    posts = [p for p in all_posts() if p["status"] == "承認済み"]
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
