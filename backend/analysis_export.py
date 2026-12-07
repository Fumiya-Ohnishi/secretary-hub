"""分析のエクスポート(2026-12-08 社長「期間を区切って、月の目標・週の目標・今の達成率・投稿の一覧(当社か Muse か)・分析結果を書き出したい。Muse に渡す」)。

流れ(社長が目標タブの「エクスポート」を押す):
1. 秘書ハブが期間の数字を集めて計算する(Claude を使わない): 目標(月・週)・フォロワー・投稿の一覧(作り手つき)・当社と Muse などの比べ・上位と下位
   → ai-company/reports/analysis/<id>/data.json
2. データ分析部(AI)に1回だけ頼み、目標ごとの今の値・達成率と、所見・次にやること・Muse に渡す文を analysis.json に書いてもらう
3. 終わったら Excel(まとめ・目標と達成率・投稿の一覧・分析・Muse に渡す文)を作ってダウンロード。Muse に渡す文は .txt でも出す
   (Muse は Instagram のアプリの中の AI なので、Excel を読めないときは「Muse に渡す文」を貼る)
"""
import csv
import datetime
import json
import re
from pathlib import Path
from typing import Dict, List, Optional

import company

OUT = company.COMPANY_DIR / "reports" / "analysis"
API_PLATFORMS = ("instagram", "threads", "youtube")
PJA = {"instagram": "Instagram", "threads": "Threads", "youtube": "YouTube", "x": "X", "note": "note", "tiktok": "TikTok"}
METRICS = ["views", "reach", "likes", "comments", "saved", "shares", "replies", "reposts"]
MJA = {"views": "閲覧数", "reach": "リーチ", "likes": "いいね", "comments": "コメント", "saved": "保存", "shares": "シェア",
       "replies": "返信", "reposts": "再投稿"}


def _num(v) -> Optional[float]:
    try:
        return float(v) if v is not None and str(v).strip() != "" else None
    except (TypeError, ValueError):
        return None


def _data_dir(account: str) -> Path:
    return company.COMPANY_DIR / "data" / ("" if account == "main" else account)


def _goals(account: str, start: datetime.date, end: datetime.date) -> Dict[str, List[dict]]:
    import goals
    out = {"month": [], "week": []}
    accs = [account] if account != goals.ALL else [goals.ALL]
    for acc in accs:
        base = goals._dir(acc)
        for kind in ("month", "week"):
            for f in sorted((base / kind).glob("*.json")) if (base / kind).exists() else []:
                try:
                    g = json.loads(f.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if kind == "month":
                    y, m = (int(x) for x in f.stem.split("-"))
                    s = datetime.date(y, m, 1)
                    e = (datetime.date(y + (m == 12), m % 12 + 1, 1) - datetime.timedelta(days=1))
                else:
                    s, e = goals._week_range(f.stem)
                if e < start or s > end:
                    continue
                out[kind].append({"period": f.stem, "range": f"{s}〜{e}", "theme": g.get("theme", ""), "status": g.get("status", ""),
                                  "goals": [{k: x.get(k, "") for k in ("id", "label", "metric", "target", "actual", "result", "note", "source")}
                                            for x in g.get("goals") or []]})
    return out


def _followers(account: str, start: datetime.date, end: datetime.date) -> List[dict]:
    f = _data_dir(account) / "followers.csv"
    if not f.exists():
        return []
    rows = list(csv.DictReader(f.open(newline="")))
    out = []
    for plat in sorted({r["platform"] for r in rows}):
        rs = sorted((r for r in rows if r["platform"] == plat and _num(r.get("followers")) is not None), key=lambda r: r["date"])
        before = [r for r in rs if r["date"] <= start.isoformat()]
        inside = [r for r in rs if start.isoformat() <= r["date"] <= end.isoformat()]
        a = (before[-1] if before else (inside[0] if inside else None))
        b = inside[-1] if inside else None
        if not a and not b:
            continue
        out.append({"platform": PJA.get(plat, plat), "start_date": a["date"] if a else "", "start": int(_num(a["followers"])) if a else None,
                    "end_date": b["date"] if b else "", "end": int(_num(b["followers"])) if b else None,
                    "change": (int(_num(b["followers"]) - _num(a["followers"])) if a and b else None)})
    return out


def _titles() -> Dict[str, dict]:
    import content
    out = {}
    root = content.drafts_dir()
    for p in root.rglob("*.md") if root.exists() else []:
        if any(x.startswith("_") for x in p.relative_to(root).parts):
            continue
        try:
            meta, _ = content.parse(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if meta.get("id"):
            out.setdefault(meta["id"], {"title": meta.get("title", ""), "file": str(p.relative_to(company.COMPANY_DIR)),
                                        "format": meta.get("format", "")})
    return out


def _posts(account: str, start: datetime.date, end: datetime.date) -> List[dict]:
    import maker
    import stats_sync
    titles = _titles()
    out = []
    accs = [account] if account != "all" else company.account_ids()
    for acc in accs:
        for plat in API_PLATFORMS:
            f = stats_sync.auto_csv(plat, acc)
            if not f.exists():
                continue
            latest: Dict[str, dict] = {}
            for r in csv.DictReader(f.open(newline="")):
                if not (start.isoformat() <= (r.get("posted_at") or "")[:10] <= end.isoformat()):
                    continue
                if r["media_id"] not in latest or r["date"] >= latest[r["media_id"]]["date"]:
                    latest[r["media_id"]] = r
            for r in latest.values():
                mk = r.get("maker")
                cid = r.get("content_id", "")
                if not mk:
                    mk, pid, _ = maker.classify(r.get("caption", ""), r.get("posted_at", ""), plat)
                    cid = pid if mk == "当社" else ""
                t = titles.get(cid, {})
                out.append({"account": acc, "posted_at": r.get("posted_at", "")[:10], "platform": PJA[plat], "kind": r.get("kind", ""),
                            "maker": mk, "content_id": cid, "title": t.get("title", ""), "file": t.get("file", ""),
                            "caption": r.get("caption", ""), "url": r.get("url", ""), "measured": r.get("date", ""),
                            **{m: _num(r.get(m)) for m in METRICS}})
        # URL で足した投稿(TikTok・YouTube・note・X。external_posts.json)
        ext = _data_dir(acc) / "external_posts.json"
        try:
            items = json.loads(ext.read_text(encoding="utf-8")) if ext.exists() else []
        except Exception:
            items = []
        for it in items:
            if not (start.isoformat() <= (it.get("posted_at") or "")[:10] <= end.isoformat()):
                continue
            mk, pid, _ = maker.classify(it.get("title", ""), it.get("posted_at", ""), it.get("platform", ""))
            nums = it.get("numbers") or {}
            out.append({"account": acc, "posted_at": it.get("posted_at", "")[:10], "platform": PJA.get(it.get("platform", ""), it.get("platform", "")),
                        "kind": "URL で追加", "maker": mk if mk == "当社" else "Muse など", "content_id": pid if mk == "当社" else "",
                        "title": it.get("title", ""), "file": "", "caption": "", "url": it.get("url", ""), "measured": "",
                        **{m: _num(nums.get(m) if m != "views" else nums.get("views", nums.get("pv"))) for m in METRICS}})
    out.sort(key=lambda x: (x["posted_at"], x["platform"]))
    return out


def _stats(posts: List[dict]) -> dict:
    groups: Dict[tuple, List[dict]] = {}
    for p in posts:
        groups.setdefault((p["platform"], p["maker"]), []).append(p)
    compare = []
    for (plat, mk), ps in sorted(groups.items()):
        row = {"platform": plat, "maker": mk, "posts": len(ps)}
        for m in METRICS:
            vals = [p[m] for p in ps if p[m] is not None]
            row[f"{m}_avg"] = round(sum(vals) / len(vals), 1) if vals else None
            row[f"{m}_sum"] = int(sum(vals)) if vals else None
        compare.append(row)
    by_kind: Dict[tuple, List[dict]] = {}
    for p in posts:
        if p["maker"] == "当社":
            by_kind.setdefault((p["platform"], p["kind"]), []).append(p)
    kinds = [{"platform": pl, "kind": k, "posts": len(ps),
              "views_avg": round(sum(p["views"] or 0 for p in ps) / len(ps), 1),
              "saved_avg": round(sum(p["saved"] or 0 for p in ps) / len(ps), 2)} for (pl, k), ps in sorted(by_kind.items())]
    ranked = sorted([p for p in posts if p["views"] is not None], key=lambda p: p["views"], reverse=True)
    pick = lambda ps: [{k: p[k] for k in ("posted_at", "platform", "kind", "maker", "content_id", "title", "url", "views", "saved", "shares")}
                       | {"caption": (p["caption"] or "")[:60]} for p in ps]
    return {"compare": compare, "by_kind": kinds, "top": pick(ranked[:5]), "bottom": pick(ranked[-5:][::-1] if len(ranked) > 5 else [])}


def prepare(account: str, start: str, end: str) -> dict:
    s, e = datetime.date.fromisoformat(start), datetime.date.fromisoformat(end)
    if e < s:
        raise ValueError("終わりの日が始まりの日より前です")
    posts = _posts(account, s, e)
    data = {"account": account, "account_label": company.account_short(account) if account != "all" and hasattr(company, "account_short") else "全社",
            "start": start, "end": end, "made": datetime.datetime.now().isoformat(timespec="minutes"),
            "goals": _goals(account, s, e), "followers": _followers(account, s, e) if account != "all" else [],
            "counts": {mk: sum(1 for p in posts if p["maker"] == mk) for mk in ("当社", "Muse など", "不明", "始める前")},
            "stats": _stats(posts), "posts": posts}
    eid = f"{account}_{start}_{end}_{datetime.datetime.now():%H%M%S}"
    d = OUT / eid
    d.mkdir(parents=True, exist_ok=True)
    (d / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"id": eid, "dir": str(d.relative_to(company.COMPANY_DIR)), "posts": len(posts), "counts": data["counts"]}


ANALYSIS_KEYS = '{"summary": "3行のまとめ", "goals": [{"kind": "month か week", "period": "2026-12 / 2026-50", "id": "A1", "current": "今の値(数字と単位)", "rate": "達成率(%。数で比べられない目標は空)", "judge": "達成 / 順調 / 遅れ / 未達 / 判定できない", "basis": "今の値の出典(ファイル:列・数えた方法)"}], "ours_vs_muse": "当社と Muse などの比べ(数字つき・3〜5行)", "findings": ["分かったこと(数字と出典つき)"], "next": ["次にやること(誰が何を)"], "for_muse": "Muse に渡す文(下の決まり)"}'


def instruction(eid: str, data: dict) -> str:
    rel = f"reports/analysis/{eid}"
    return (f"社長が目標タブで「分析をエクスポート」を押した({data['account_label']}・{data['start']}〜{data['end']})。"
            f"秘書ハブが集めた数字 {rel}/data.json を読み、{rel}/analysis.json を JSON だけで書く(形: {ANALYSIS_KEYS})。"
            "決まり: ①目標(goals の月・週の全部)ごとに、測り方(metric)どおりに今の値を出し、目標値と比べた達成率(%)と判定を書く。数え方は data.json・data/ の表・投稿ファイルで確かめ、根拠を basis に書く。数えられないものは「判定できない」と理由 "
            "②投稿の作り手(maker)の 当社 / Muse など を混ぜない。当社の企画の効き目は当社の行だけで言う。Muse などは別に比べる(data/README.md・P-131) "
            "③数字は data.json と出典のあるものだけ。架空の数字を書かない。投稿が少ない(5本未満)ときは「本数が少なく言い切れない」と書く "
            "④for_muse: 社長が Instagram の Muse(Meta の AI)に貼る文。期間・目標と今の達成率・当社と Muse などの比べ・よかった投稿と悪かった投稿(URL つき)・次に試すこと を、1,500字以内の平文で。社内の略語(T-番号・ファイル名・部署名)を使わない "
            "⑤作業はこのファイルを書くまで。投稿ファイル・目標のファイルは直さない。タスクを起票しない")


async def start(account: str, start_d: str, end_d: str) -> dict:
    import agent
    r = prepare(account, start_d, end_d)
    data = json.loads((OUT / r["id"] / "data.json").read_text(encoding="utf-8"))
    job = agent.start_job("分析", instruction(r["id"], data), f"分析のエクスポート({data['account_label']} {start_d}〜{end_d})")
    (OUT / r["id"] / "job.txt").write_text(job["id"], encoding="utf-8")
    return {**r, "job": job["id"]}


def status(eid: str) -> dict:
    import agent
    d = _dir(eid)
    job_id = (d / "job.txt").read_text().strip() if (d / "job.txt").exists() else ""
    job = agent.jobs.get(job_id) or {}
    has = (d / "analysis.json").exists()
    st = "done" if has and job.get("status") != "running" else job.get("status") or ("done" if has else "unknown")
    return {"id": eid, "job": job_id, "status": st, "analysis": has, "started": job.get("started"), "finished": job.get("finished")}


def _dir(eid: str) -> Path:
    if not re.fullmatch(r"[\w\-]+", eid or ""):
        raise ValueError("id が正しくありません")
    d = OUT / eid
    if not (d / "data.json").exists():
        raise KeyError("その書き出しは見つかりません")
    return d


def _analysis(d: Path) -> dict:
    f = d / "analysis.json"
    if not f.exists():
        return {}
    t = f.read_text(encoding="utf-8")
    try:
        return json.loads(t)
    except Exception:
        m = re.search(r"\{.*\}", t, re.S)  # 前後に文が付いていても読む
        try:
            return json.loads(m.group(0)) if m else {}
        except Exception:
            return {}


def muse_text(eid: str) -> str:
    d = _dir(eid)
    a = _analysis(d)
    if a.get("for_muse"):
        return a["for_muse"]
    data = json.loads((d / "data.json").read_text(encoding="utf-8"))
    lines = [f"{data['account_label']} の分析({data['start']}〜{data['end']})", "",
             "投稿の本数: " + "・".join(f"{k} {v}本" for k, v in data["counts"].items() if v)]
    for row in data["stats"]["compare"]:
        lines.append(f"{row['platform']}({row['maker']}): {row['posts']}本・閲覧数の平均 {row['views_avg'] if row['views_avg'] is not None else '—'}・保存の平均 {row['saved_avg'] if row['saved_avg'] is not None else '—'}")
    lines += ["", "閲覧数の多かった投稿:"] + [f"- {p['posted_at']} {p['platform']} {p['maker']} 閲覧 {int(p['views'])} {p['url']}" for p in data["stats"]["top"]]
    return "\n".join(lines)


def build_xlsx(eid: str) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    d = _dir(eid)
    data = json.loads((d / "data.json").read_text(encoding="utf-8"))
    a = _analysis(d)
    wb = Workbook()
    bold, head_fill = Font(bold=True), PatternFill("solid", fgColor="EEF0F3")
    wrap = Alignment(wrap_text=True, vertical="top")

    def sheet(ws, header, rows, widths):
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = bold, head_fill
        for r in rows:
            ws.append(["" if v is None else v for v in r])
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = wrap
        ws.freeze_panes = "A2"

    # まとめ
    ws = wb.active
    ws.title = "まとめ"
    info = [("アカウント", data["account_label"]), ("期間", f"{data['start']}〜{data['end']}"), ("作った日時", data["made"]),
            ("投稿の本数", "・".join(f"{k} {v}本" for k, v in data["counts"].items() if v) or "0本"),
            ("分析", "データ分析部(AI)" if a else "データ分析部の文はまだありません(数字の集計だけ)"),
            ("まとめ", a.get("summary", "")), ("当社と Muse などの比べ", a.get("ours_vs_muse", ""))]
    for k, v in info:
        ws.append([k, v])
    ws.append([])
    ws.append(["媒体", "作り手", "本数"] + [f"{MJA[m]}の平均" for m in METRICS])
    for c in ws[ws.max_row]:
        c.font, c.fill = bold, head_fill
    for row in data["stats"]["compare"]:
        ws.append([row["platform"], row["maker"], row["posts"]] + ["" if row[f"{m}_avg"] is None else row[f"{m}_avg"] for m in METRICS])
    ws.append([])
    ws.append(["フォロワー", "始め(日付)", "始め", "終わり(日付)", "終わり", "増減"])
    for c in ws[ws.max_row]:
        c.font, c.fill = bold, head_fill
    for f in data["followers"]:
        ws.append([f["platform"], f["start_date"], f["start"], f["end_date"], f["end"], f["change"]])
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 22, 60
    for row in ws.iter_rows():
        for c in row:
            c.alignment = wrap
    for r in range(1, len(info) + 1):
        ws.cell(r, 1).font = bold

    # 目標と達成率
    judged = {(g.get("period"), g.get("id")): g for g in a.get("goals") or []}
    rows = []
    for kind, ja in (("month", "月"), ("week", "週")):
        for gset in data["goals"][kind]:
            for g in gset["goals"]:
                j = judged.get((gset["period"], g["id"]), {})
                rows.append([f"{ja} {gset['period']}", g["id"], g["label"], g["target"], j.get("current", g.get("actual", "")),
                             j.get("rate", ""), j.get("judge", g.get("result", "")), g["metric"], j.get("basis", "")])
    sheet(wb.create_sheet("目標と達成率"), ["期間", "番号", "目標", "目標値", "今の値", "達成率(%)", "判定", "測り方", "根拠"], rows,
          [14, 7, 34, 18, 18, 10, 12, 50, 40])

    # 投稿の一覧
    rows = [[p["posted_at"], p["platform"], p["kind"], p["maker"], p["content_id"], p["title"], (p["caption"] or "")[:80], p["url"]]
            + [p[m] for m in METRICS] + [p["measured"]] for p in data["posts"]]
    ws = wb.create_sheet("投稿の一覧")
    sheet(ws, ["投稿日", "媒体", "形式", "作り手", "当社の番号", "題", "本文の頭", "URL"] + [MJA[m] for m in METRICS] + ["数字を取った日"], rows,
          [11, 10, 10, 10, 14, 30, 40, 36] + [8] * len(METRICS) + [12])
    ws.auto_filter.ref = ws.dimensions
    fills = {"当社": PatternFill("solid", fgColor="E6F4EA"), "Muse など": PatternFill("solid", fgColor="F3E8FD")}
    for r in ws.iter_rows(min_row=2):
        f = fills.get(r[3].value)
        if f:
            r[3].fill = f

    # 分析
    rows = [["分かったこと", x] for x in a.get("findings") or []] + [["次にやること", x] for x in a.get("next") or []]
    rows += [["形式別(当社)", f"{k['platform']} {k['kind']}: {k['posts']}本・閲覧数の平均 {k['views_avg']}・保存の平均 {k['saved_avg']}"] for k in data["stats"]["by_kind"]]
    rows += [["閲覧数の上位", f"{p['posted_at']} {p['platform']} {p['maker']} 閲覧 {int(p['views'])} {p['title'] or p['caption']} {p['url']}"] for p in data["stats"]["top"]]
    rows += [["閲覧数の下位", f"{p['posted_at']} {p['platform']} {p['maker']} 閲覧 {int(p['views'])} {p['title'] or p['caption']} {p['url']}"] for p in data["stats"]["bottom"]]
    sheet(wb.create_sheet("分析"), ["項目", "中身"], rows, [16, 110])

    # Muse に渡す文
    ws = wb.create_sheet("Muse に渡す文")
    ws.append(["Muse に貼る文(このセルをコピーするか、一緒に書き出した .txt を使う)"])
    ws["A1"].font = bold
    ws.append([muse_text(eid)])
    ws["A2"].alignment = wrap
    ws.column_dimensions["A"].width = 120

    out = d / f"分析_{data['account_label']}_{data['start']}_{data['end']}.xlsx"
    wb.save(out)
    (d / "Muse に渡す文.txt").write_text(muse_text(eid), encoding="utf-8")
    return out
