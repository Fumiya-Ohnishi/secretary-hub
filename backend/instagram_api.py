"""Instagram の数字を Meta 公式の Graph API で取る(ログイン・画面の自動操作はしない)。

できること(運用アカウントがプロアカウントで、Facebook ページとつながっていること):
- 他のプロアカウントのフォロワー数・投稿数・最近の投稿(種類・いいね・コメント)= Business Discovery
- ハッシュタグの人気投稿(週30タグまで。投稿者名は返らない)
- 自社アカウントのフォロワー数・投稿数

backend/.env:
  IG_ACCESS_TOKEN=   Graph API エクスプローラーで発行したトークン(短い期限のものでよい。秘書ハブが長期に交換して backend/data に保存)
  META_APP_ID=       Meta の開発者画面のアプリID(長期への交換に使う)
  META_APP_SECRET=   同じくアプリシークレット
  IG_USER_ID=        (任意)自社の Instagram ビジネスアカウントID。空なら自動で探す
  (別アカウント)IG_SUB_ACCESS_TOKEN= / IG_SUB_USER_ID=  … 2026-11-12 追加。アプリID・シークレットは同じものを使う
手順は ai-company の playbooks/account_connect.md(アカウント連携マニュアル)
"""
import datetime
import json
import os
import re
from pathlib import Path
from typing import Dict, List, Optional

import httpx

VERSION = os.getenv("META_GRAPH_VERSION", "v23.0").strip()
API = f"https://graph.facebook.com/{VERSION}"
DATA_DIR = Path(__file__).resolve().parent / "data"  # git に入らない場所
CACHE = DATA_DIR / "meta_token.json"


def _env(name: str, account: str = "main") -> str:
    """本アカウントは IG_ACCESS_TOKEN、別アカウントは IG_SUB_ACCESS_TOKEN のように読む"""
    key = name if account == "main" else name.replace("IG_", f"IG_{account.upper()}_", 1)  # sub → IG_SUB_…、sub2 → IG_SUB2_…
    return os.getenv(key, "").strip()


def _cache_path(account: str = "main") -> Path:
    return CACHE if account == "main" else DATA_DIR / f"meta_token_{account}.json"


class IGError(Exception):
    pass


def token_status(account: str = "main") -> str:
    c = _cache(account)
    if c.get("kind") == "page":
        return "期限なし(ページのトークン)"
    if c.get("expires"):
        return f"{c['expires'][:10]} まで"
    return "短い期限(約1時間。META_APP_ID と META_APP_SECRET を入れると長期にできます)" if c.get("token") else "未設定"


def configured(account: str = "main") -> bool:
    return bool(_env("IG_ACCESS_TOKEN", account) or _cache(account).get("token"))


def _cache(account: str = "main") -> dict:
    try:
        return json.loads(_cache_path(account).read_text())
    except Exception:
        return {}


def _save_cache(d: dict, account: str = "main"):
    path = _cache_path(account)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(d, ensure_ascii=False))
    try:
        path.chmod(0o600)
    except Exception:
        pass


async def _get(path: str, params: dict, token: Optional[str] = None, account: str = "main") -> dict:
    params = {**params, "access_token": token or await access_token(account)}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{API}/{path.lstrip('/')}", params=params)
    data = r.json() if r.headers.get("content-type", "").startswith(("application/json", "text/javascript")) else {}
    if r.status_code >= 400 or "error" in data:
        err = (data.get("error") or {})
        msg = err.get("message") or r.text[:200]
        code = err.get("code")
        if code == 190:
            msg = "トークンの期限切れか無効です。Graph API エクスプローラーで発行し直して .env の IG_ACCESS_TOKEN(別アカウントは IG_SUB_ACCESS_TOKEN)を替えてください"
        elif code in (4, 17, 32, 613):
            msg = "Meta の利用回数の上限に達しました。1時間ほど待ってください"
        elif code == 10 or code == 200:
            msg = f"権限が足りません({msg})。トークンに instagram_basic・pages_show_list・pages_read_engagement・instagram_manage_insights を付けてください"
        raise IGError(msg)
    return data


async def access_token(account: str = "main") -> str:
    """使うトークン。.env のものが変わっていれば、長期(約60日)に交換して保存する。期限が近ければ延長する"""
    env_tok = _env("IG_ACCESS_TOKEN", account)
    c = _cache(account)
    if env_tok and c.get("source") != env_tok[-12:]:
        c = {"token": env_tok, "source": env_tok[-12:], "expires": ""}
        c.update(await _exchange(env_tok))
        # 長期のユーザートークンから取ったページのトークンは期限が無い。それを使えば作り直しが要らない
        if c.get("expires"):
            try:
                found = await _find_ig(token=c["token"], account=account)
                c.update(ig_user_id=found["ig_user_id"], ig_username=found["ig_username"])
                if found.get("page_token"):
                    c.update(token=found["page_token"], expires="", kind="page")
            except IGError:
                pass
        _save_cache(c, account)
    elif c.get("expires") and c.get("kind") != "page":
        try:
            left = datetime.datetime.fromisoformat(c["expires"]) - datetime.datetime.now()
            if left < datetime.timedelta(days=10):
                c.update(await _exchange(c["token"]))
                _save_cache(c, account)
        except Exception:
            pass
    if not c.get("token"):
        raise IGError(("IG_ACCESS_TOKEN" if account == "main" else "IG_SUB_ACCESS_TOKEN") + " が未設定です(手順: playbooks/account_connect.md)")
    return c["token"]


async def _exchange(tok: str) -> dict:
    app_id, secret = os.getenv("META_APP_ID", "").strip(), os.getenv("META_APP_SECRET", "").strip()
    if not (app_id and secret):
        return {}  # 交換できない(短い期限のまま使う)
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"{API}/oauth/access_token", params={"grant_type": "fb_exchange_token", "client_id": app_id,
                                                            "client_secret": secret, "fb_exchange_token": tok})
    d = r.json()
    if "access_token" not in d:
        return {}
    exp = datetime.datetime.now() + datetime.timedelta(seconds=int(d.get("expires_in") or 60 * 86400))
    return {"token": d["access_token"], "expires": exp.isoformat(timespec="seconds")}


def _account_ids() -> list:
    try:
        import company
        return company.account_ids()
    except Exception:
        return ["main"]


def _want_username(account: str) -> str:
    """アカウントタブに登録した Instagram の URL から、つなぎたいユーザー名を読む(1つのトークンで複数のページが見えるとき用)"""
    try:
        import company
        for x in company.account_sets():
            if x.get("id") == account:
                return username_from((x.get("urls", {}).get("instagram") or {}).get("url", "")).lower()
    except Exception:
        pass
    return ""


async def _find_ig(token: Optional[str] = None, account: str = "main") -> dict:
    """トークンから、つながった Instagram プロアカウントを探す。見つからなければ、何が見えたかを添えて IGError。
    2026-11-16: 1つのトークンで本アカウントと別アカウントの両方のページを許可しても、登録した URL のユーザー名と同じものを選ぶ"""
    fields = "name,access_token,instagram_business_account{id,username},connected_instagram_account{id,username}"
    try:
        pages = (await _get("me/accounts", {"fields": fields, "limit": 100}, token=token)).get("data", [])
    except IGError as e:
        if "accounts" not in str(e):
            raise
        pages = []  # ページ用のトークン(me がページ自身)のときは一覧が無い。下で me に直接聞く
    want = _want_username(account)
    if want:  # 登録したユーザー名のページを先に見る
        pages = sorted(pages, key=lambda p: 0 if ((p.get("instagram_business_account") or p.get("connected_instagram_account") or {}).get("username", "").lower() == want) else 1)
    found_any = None
    for p in pages:
        ig = p.get("instagram_business_account") or p.get("connected_instagram_account")
        if not ig and p.get("access_token"):  # 一覧に出ないときは、ページのトークンでページ自身に聞く
            try:
                d = await _get(p["id"], {"fields": "instagram_business_account{id,username},connected_instagram_account{id,username}"}, token=p["access_token"])
                ig = d.get("instagram_business_account") or d.get("connected_instagram_account")
            except IGError:
                pass
        if ig:
            hit = {"ig_user_id": ig["id"], "ig_username": ig.get("username", ""), "page": p.get("name", ""), "page_token": p.get("access_token", "")}
            others = {_want_username(a) for a in _account_ids() if a != account} - {""}
            if (not want and hit["ig_username"].lower() not in others) or hit["ig_username"].lower() == want:
                return hit
            found_any = found_any or hit
    if found_any:
        raise IGError(f"トークンで見えたインスタは @{found_any['ig_username']} で、このアカウントのものではありません(登録: @{want or '未登録'})。"
                      f"トークンを作るとき、@{want} とそのページにもチェックを入れてください")
    if not pages:
        # ページのトークンの場合は me がページ自身
        try:
            d = await _get("me", {"fields": "name,instagram_business_account{id,username},connected_instagram_account{id,username}"}, token=token)
            ig = d.get("instagram_business_account") or d.get("connected_instagram_account")
            if ig:
                return {"ig_user_id": ig["id"], "ig_username": ig.get("username", ""), "page": d.get("name", ""), "page_token": ""}
        except IGError:
            pass
        raise IGError("トークンから Facebook ページが1つも見えません。グラフAPIエクスプローラーでトークンを発行し直すとき、"
                      "確認画面で「Ai秘書セナ」のページにチェックを入れてください(pages_show_list の許可も必要)")
    names = "・".join(p.get("name", "?") for p in pages)
    raise IGError(f"見えているページ({names})に、Instagram のプロアカウントがつながっていません。"
                  "トークンを発行し直すとき、確認画面で Instagram の @アカウントにもチェックを入れてください(instagram_basic の許可も必要)")


async def my_ig_id(account: str = "main") -> str:
    if _env("IG_USER_ID", account):
        return _env("IG_USER_ID", account)
    c = _cache(account)
    if c.get("ig_user_id"):
        return c["ig_user_id"]
    found = await _find_ig(token=await access_token(account), account=account)
    c.update(ig_user_id=found["ig_user_id"], ig_username=found["ig_username"])
    if found.get("page_token") and c.get("kind") != "page" and c.get("expires"):
        c.update(token=found["page_token"], expires="", kind="page")  # 期限なしのページ用トークンに切り替える
    _save_cache(c, account)
    return c["ig_user_id"]


MEDIA_FIELDS = "caption,media_type,media_product_type,like_count,comments_count,timestamp,permalink"


async def me(account: str = "main") -> dict:
    uid = await my_ig_id(account)
    return await _get(uid, {"fields": "username,followers_count,follows_count,media_count"}, account=account)


# ---------- 自社の投稿ごとの数字(2026-11-12 社長: 投稿の閲覧数も自動で取りたい) ----------
# Meta の 2025年以降の指標: views(閲覧数)・reach・saved・shares・total_interactions(いいね・コメントは投稿の項目)
MEDIA_METRICS = ["views", "reach", "saved", "shares", "total_interactions"]


async def my_media(account: str = "main", limit: int = 50) -> List[dict]:
    """自社アカウントの最近の投稿と、投稿ごとの数字(取れない指標は空のまま)"""
    uid = await my_ig_id(account)
    d = await _get(f"{uid}/media", {"fields": "id," + MEDIA_FIELDS, "limit": limit}, account=account)
    out, retries = [], 0
    recent = (datetime.date.today() - datetime.timedelta(days=10)).isoformat()
    for m in d.get("data", []):
        row = {"media_id": m["id"], "posted_at": (m.get("timestamp") or "")[:10], **_media(m)}
        metrics = list(MEDIA_METRICS)
        vals: Dict[str, Optional[int]] = {}
        for _ in range(3):  # 古い投稿・種類によって使えない指標があれば、その指標を外して取り直す
            try:
                ins = await _get(f"{m['id']}/insights", {"metric": ",".join(metrics)}, account=account)
                for it in ins.get("data", []):
                    v = (it.get("values") or [{}])[0].get("value")
                    if v is None:
                        v = (it.get("total_value") or {}).get("value")
                    vals[it.get("name")] = v
                break
            except IGError as e:
                bad = [x for x in metrics if x in str(e)]
                if not bad:
                    break
                metrics = [x for x in metrics if x not in bad]
                if not metrics:
                    break
        if row.get("kind") == "カルーセル" and not any(vals.get(k) for k in MEDIA_METRICS) \
                and row["posted_at"] >= recent and retries < 6:  # Meta の回数の上限(1時間に約200回)を超えないよう、1回に6本まで
            retries += 1
            # 2026-12-07 社長「カルーセルの保存の取り込みも早く直して」: カルーセルだけ全部0で入る(画面では1以上・T-807 A)。
            # 別の聞き方で取り直し、一番大きい値を使う。Meta の答えはそのまま診断のファイルに残す(原因を確かめるため)
            alt = await _carousel_retry(m["id"], account)
            for k in MEDIA_METRICS:
                v = alt["best"].get(k)
                if v is not None and (vals.get(k) is None or v > (vals.get(k) or 0)):
                    vals[k] = v
            _diag(account, {"media_id": m["id"], "posted_at": row["posted_at"], "url": row.get("url"), "first": dict(vals), **alt})
        row.update({k: vals.get(k) for k in MEDIA_METRICS})
        out.append(row)
    return out


def _num(v):
    if isinstance(v, dict):
        v = v.get("value")
    return v if isinstance(v, (int, float)) else None


async def _carousel_retry(media_id: str, account: str) -> dict:
    """カルーセルの数字を3通りで聞き直す: ①指標を1つずつ ②期間 lifetime を明示 ③投稿の項目 insights として"""
    raw, best = {}, {}

    def keep(name, v):
        v = _num(v)
        if v is not None and v > (best.get(name) or 0):
            best[name] = v
        elif v is not None and name not in best:
            best[name] = v

    for k in MEDIA_METRICS:
        for label, params in ((f"one:{k}", {"metric": k}), (f"lifetime:{k}", {"metric": k, "period": "lifetime"})):
            try:
                d = await _get(f"{media_id}/insights", params, account=account)
                raw[label] = d.get("data")
                for it in d.get("data", []):
                    keep(it.get("name"), (it.get("values") or [{}])[0].get("value") if it.get("values") else (it.get("total_value") or {}).get("value"))
            except IGError as e:
                raw[label] = f"error: {e}"
    try:
        d = await _get(media_id, {"fields": "like_count,comments_count,media_product_type,is_shared_to_feed,"
                                            "children{media_type},insights.metric(" + ",".join(MEDIA_METRICS) + ")"}, account=account)
        raw["fields"] = d
        for it in ((d.get("insights") or {}).get("data") or []):
            keep(it.get("name"), (it.get("values") or [{}])[0].get("value") if it.get("values") else (it.get("total_value") or {}).get("value"))
    except IGError as e:
        raw["fields"] = f"error: {e}"
    return {"best": best, "raw": raw}


DIAG = DATA_DIR / "ig_carousel_diag.json"


def _diag(account: str, entry: dict):
    """カルーセルの聞き直しの記録(直近40件)。秘書ハブの /api/ig/carousel_diag で見られる"""
    try:
        d = json.loads(DIAG.read_text()) if DIAG.exists() else []
    except Exception:
        d = []
    entry = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "account": account, **entry}
    d = [x for x in d if not (x.get("media_id") == entry["media_id"] and x.get("at", "")[:10] == entry["at"][:10])] + [entry]
    DATA_DIR.mkdir(exist_ok=True)
    DIAG.write_text(json.dumps(d[-40:], ensure_ascii=False, indent=1))


def carousel_diag() -> list:
    try:
        return json.loads(DIAG.read_text())
    except Exception:
        return []


def username_from(url: str) -> str:
    m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", url or "")
    if not m or m.group(1) in ("p", "reel", "reels", "explore", "stories"):
        raise IGError("Instagram のプロフィール URL(https://www.instagram.com/ユーザー名/)を渡してください")
    return m.group(1)


async def discover(username: str, posts: int = 12) -> dict:
    """他のプロアカウントの公開データ。個人アカウントは取れない(Meta の仕様)"""
    uid = await my_ig_id()
    f = (f"business_discovery.username({username}){{username,name,biography,followers_count,follows_count,media_count,"
         f"media.limit({posts}){{{MEDIA_FIELDS}}}}}")
    try:
        d = await _get(uid, {"fields": f})
    except IGError as e:
        if "Invalid user id" in str(e) or "Cannot find User" in str(e) or "cannot be found" in str(e):
            raise IGError(f"{username} はプロアカウントではないか、見つかりません(個人アカウントは Meta の仕組みで取れません)")
        raise
    bd = d.get("business_discovery") or {}
    media = (bd.get("media") or {}).get("data", [])
    return {"username": bd.get("username", username), "name": bd.get("name", ""), "biography": bd.get("biography", ""),
            "followers": bd.get("followers_count"), "following": bd.get("follows_count"), "posts": bd.get("media_count"),
            "recent": [_media(m) for m in media]}


def _media(m: dict) -> dict:
    kind = "リール" if m.get("media_product_type") == "REELS" else {"CAROUSEL_ALBUM": "カルーセル", "VIDEO": "動画", "IMAGE": "画像"}.get(m.get("media_type"), m.get("media_type"))
    return {"kind": kind, "likes": m.get("like_count"), "comments": m.get("comments_count"), "at": (m.get("timestamp") or "")[:10],
            "url": m.get("permalink"), "caption": (m.get("caption") or "")[:300]}


async def hashtag_top(tag: str, limit: int = 15) -> List[dict]:
    """ハッシュタグの人気投稿(1週間に30タグまで)。投稿者名は返らない"""
    uid = await my_ig_id()
    h = await _get("ig_hashtag_search", {"user_id": uid, "q": tag.lstrip("#")})
    if not h.get("data"):
        return []
    hid = h["data"][0]["id"]
    d = await _get(f"{hid}/top_media", {"user_id": uid, "fields": MEDIA_FIELDS, "limit": limit})
    return [_media(m) for m in d.get("data", [])]


def summarize(acc: dict) -> dict:
    """投稿の種類ごとの平均反応と、反応が多い投稿上位3件"""
    by: Dict[str, List[int]] = {}
    for m in acc["recent"]:
        by.setdefault(m["kind"], []).append((m["likes"] or 0) + (m["comments"] or 0))
    top = sorted(acc["recent"], key=lambda m: (m["likes"] or 0) + (m["comments"] or 0), reverse=True)[:3]
    return {"mix": {k: {"件数": len(v), "平均反応": round(sum(v) / len(v))} for k, v in by.items()}, "top": top}


async def refresh_watched() -> dict:
    """監視中の Instagram 参考アカウントの数字を取り、台帳(CSV・Notion)と、部署が読む資料に書く"""
    import company
    import watch
    out_dir = company.COMPANY_DIR / "strategy" / "research" / "accounts" / "_api"
    out_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today().isoformat()
    ok, ng = [], []
    for row in watch.monitored():
        if row.get("platform") != "Instagram":
            continue
        try:
            acc = await discover(username_from(row["url"]))
        except IGError as e:
            ng.append(f"{row['account']}: {e}")
            continue
        s = summarize(acc)
        (out_dir / f"{acc['username']}.json").write_text(json.dumps({"checked": today, **acc, "summary": s}, ensure_ascii=False, indent=1), encoding="utf-8")
        upd = {"url": row["url"], "account": row.get("account") or acc["username"], "platform": "Instagram",
               "followers": acc["followers"], "posts": acc["posts"], "checked": today, "source": "Instagram Graph API(Business Discovery)",
               "patterns": " / ".join(f"{k} {v['件数']}件・平均反応{v['平均反応']}" for k, v in s["mix"].items())}
        watch.updates_dir().mkdir(parents=True, exist_ok=True)
        (watch.updates_dir() / f"{today}_api_{acc['username']}.json").write_text(json.dumps(upd, ensure_ascii=False), encoding="utf-8")
        ok.append(acc["username"])
    n = await watch.sync_updates()
    return {"ok": ok, "ng": ng, "synced": n}
