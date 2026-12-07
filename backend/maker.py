"""投稿を「どこで作ったか」で見分ける(2026-12-08 社長 A「Muse でも投稿を作って出している。どっちが作った投稿か分かるように」)。

API で取った投稿の本文を、会社の投稿ファイル(content/drafts の全部・両アカウント・速報も)の本文と照らし合わせる。
- 当社      … 当社の投稿ファイルの本文とはっきり合う
- Muse など … どの投稿ファイルにも似ていない(社長が Muse など会社の外で作った投稿)
- 不明      … 少しだけ似ている(社長が投稿のときに大きく書き換えた など)。表に出すだけで、社長には知らせない
- 始める前  … 会社を始める前(COMPANY_START より前)の投稿
比べ方: 本文の空白・記号・ハッシュタグ・絵文字を除き、12字ずつの切れ端が投稿ファイルの中にいくつあるかの割合(書き足し・見出しの場所の違いに強い)。
版違い(v2・h3 など)は同じ投稿として扱う(どれと合っても「当社」)。
"""
import re
import time
import unicodedata
from typing import Dict, List, Optional, Tuple

import company

COMPANY_START = "2026-11-06"  # Notion のタスク表を作り、会社として投稿を作り始めた日
SURE, NONE = 0.6, 0.2  # 合う割合がこれ以上なら当社、これ以下なら Muse など(あいだは不明)
SHINGLE = 12
LABELS = ("当社", "Muse など", "不明", "始める前")

_cache: Dict[str, object] = {"at": 0.0, "docs": []}


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    t = re.sub(r"#\S+", "", t)
    t = re.sub(r"https?://\S+", "", t)
    return re.sub(r"[\s\W_]+", "", t).lower()


def _docs() -> List[Tuple[str, str, str]]:
    """(投稿の id, 媒体, 本文を整えたもの)。5分ごとに読み直す"""
    if time.time() - float(_cache["at"]) < 300 and _cache["docs"]:
        return _cache["docs"]  # type: ignore
    import content
    root = content.drafts_dir()
    docs = []
    for p in root.rglob("*.md") if root.exists() else []:
        rel = p.relative_to(root).parts
        if any(x.startswith("_") for x in rel):  # 作業用(_work・_check.md など)は投稿ではない
            continue
        try:
            meta, body = content.parse(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not meta.get("platform"):
            continue
        docs.append((meta.get("id") or p.stem, meta.get("platform", ""), norm(meta.get("title", "") + body)))
    _cache.update(at=time.time(), docs=docs)
    return docs


def score(caption: str, doc: str) -> float:
    c = norm(caption)
    if len(c) < SHINGLE:
        return 1.0 if c and c in doc else 0.0
    parts = [c[i:i + SHINGLE] for i in range(0, len(c) - SHINGLE + 1, 4)]
    return sum(1 for s in parts if s in doc) / len(parts)


def classify(caption: str, posted_at: str = "", platform: str = "") -> Tuple[str, str, float]:
    """(見分け, 合った投稿の id, 合う割合)。同じくらい合う投稿が複数あれば、同じ媒体の投稿ファイルを選ぶ(note の記事が IG の本文を引いている など)"""
    if posted_at and posted_at[:10] < COMPANY_START:
        return "始める前", "", 0.0
    if not norm(caption):
        return "不明", "", 0.0  # 本文の無い投稿(写真だけなど)は見分けられない
    scored = [(score(caption, doc), plat == platform, pid) for pid, plat, doc in _docs()]
    best = max((x[0] for x in scored), default=0.0)
    near = [x for x in scored if x[0] >= best - 0.1 and x[0] > 0]
    best_id = max(near, key=lambda x: (x[1], x[0]))[2] if near else ""
    if best >= SURE:
        return "当社", best_id, round(best, 2)
    if best <= NONE:
        return "Muse など", "", round(best, 2)
    return "不明", best_id, round(best, 2)


def label_rows(rows: List[dict], caption_of: Optional[Dict[str, str]] = None, platform: str = "") -> int:
    """auto_*.csv の行に maker と content_id(本文で合った当社の投稿の id。合わなければ空)を書く。caption_of に API の本文の全文があればそちらで比べる。書いた行数を返す"""
    n = 0
    memo: Dict[str, Tuple[str, str, float]] = {}
    for r in rows:
        mid = r.get("media_id", "")
        if mid not in memo:
            memo[mid] = classify((caption_of or {}).get(mid) or r.get("caption", ""), r.get("posted_at", ""), platform)
        kind, pid, _ = memo[mid]
        if r.get("maker") != kind:
            r["maker"] = kind
            n += 1
        # content_id は本文で合った投稿にそろえる(これまでの「投稿した日」だけの結びつけは、同じ日の Muse の投稿にも当社の id を付けていた)
        cid = pid if kind == "当社" else ""
        if kind != "始める前" and r.get("content_id", "") != cid:
            r["content_id"] = cid
    return n
