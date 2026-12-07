import React, { useEffect, useState } from "react";
import { getGoals, startAnalysisExport, getAnalysisExport, getAnalysisMuse } from "./api.js";

/* 目標タブ(2026-12-07 社長 A): 月と週を選ぶと、その期間の目標・実績・PDCA・施策の効き目が見られる。
   中身は ai-company/data/goals/(月=全体会議で戦略部、週=月曜の企画会議で決め、金曜の振り返り会議で実績を書く) */
const RESULT_CLASS = {
  "達成": "g-ok", "効いた": "g-ok", "一部達成": "g-mid", "判断できない": "g-mid",
  "未達": "g-ng", "効かなかった": "g-ng", "やめた": "g-off",
  "判定前": "g-wait", "記録なし": "g-off", "未計測": "g-off",
};
const Chip = ({ v }) => v ? <span className={`chip2 ${RESULT_CLASS[v] || "g-wait"}`}>{v}</span> : null;
const shiftMonth = (m, n) => { const [y, mo] = m.split("-").map(Number); const d = new Date(y, mo - 1 + n, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; };
const monthLabel = (m) => { const [y, mo] = m.split("-"); return `${y}年${Number(mo)}月`; };
const weekLabel = (w) => `${Number(w.split("-")[1])}週`;

function Count({ goals }) {
  const n = (r) => goals.filter((g) => g.result === r).length;
  const done = n("達成"), part = n("一部達成"), ng = n("未達"), wait = goals.length - done - part - ng;
  return <span className="g-count">達成 <b>{done}</b> ・ 一部 <b>{part}</b> ・ 未達 <b>{ng}</b> ・ 判定前など <b>{wait}</b></span>;
}

function GoalBlock({ title, data, empty }) {
  if (!data) return (
    <section className="card g-block"><div className="card-head"><h3>{title}</h3><span className="chip2 g-off">未作成</span></div>
      <p className="muted small">{empty}</p></section>
  );
  if (data.error) return <section className="card g-block"><div className="card-head"><h3>{title}</h3></div><p className="small">読めませんでした: {data.error}</p></section>;
  const goals = data.goals || [], p = data.pdca || {}, ms = data.measures || [];
  return (
    <section className="card g-block">
      <div className="card-head">
        <h3>{title}</h3>
        <span className="g-meta">
          <span className="chip2 g-wait">{data.status || "—"}</span>
          {data.decided && <span className="muted small">決めた日 {data.decided}{data.decided_by ? `・${data.decided_by}` : ""}</span>}
        </span>
      </div>
      {data.theme && <p className="g-theme">{data.theme}</p>}

      <h4 className="g-h">目標と実績 {goals.length > 0 && <Count goals={goals} />}</h4>
      {goals.length === 0 ? <p className="muted small">この期間に決めた目標の記録はありません。</p> : (
        <div className="g-table" role="table">
          {goals.map((g) => (
            <div key={g.id || g.label} className="g-row" role="row">
              <div className="g-res"><Chip v={g.result || "判定前"} /></div>
              <div className="g-main">
                <div className="g-label">{g.id && <span className="g-id">{g.id}</span>}{g.label}</div>
                <div className="g-nums"><span>目標 <b>{g.target || "—"}</b></span><span>実績 <b>{g.actual || "—"}</b></span></div>
                {g.metric && <div className="g-sub">測り方: {g.metric}</div>}
                {g.note && <div className="g-sub">{g.note}</div>}
                {g.source && <div className="g-src">出典: {g.source}</div>}
              </div>
            </div>
          ))}
        </div>
      )}

      {(p.plan || p.do || p.check || p.act) && (<>
        <h4 className="g-h">PDCA</h4>
        <div className="g-pdca">
          {[["P", "計画(決めたこと)", p.plan], ["D", "実行(やったこと)", p.do], ["C", "評価(結果と分かったこと)", p.check], ["A", "改善(次の手)", p.act]].map(([k, l, v]) => (
            <div key={k} className={`g-p g-p-${k}`}><div className="g-p-h"><b>{k}</b> {l}</div><div className="g-p-t">{v || "—"}</div></div>
          ))}
        </div>
      </>)}

      {ms.length > 0 && (<>
        <h4 className="g-h">施策の効き目</h4>
        <div className="g-table">
          {ms.map((m, i) => (
            <div key={i} className="g-row">
              <div className="g-res"><Chip v={m.result || "判定前"} /></div>
              <div className="g-main">
                <div className="g-label">{m.name}</div>
                {m.hypothesis && <div className="g-sub">ねらい: {m.hypothesis}</div>}
                <div className="g-nums">{m.metric && <span>見る数字 <b>{m.metric}</b></span>}<span>前 <b>{m.before || "—"}</b></span><span>後 <b>{m.after || "—"}</b></span>{m.judged && <span>判定日 <b>{m.judged}</b></span>}</div>
                {m.next && <div className="g-sub">次: {m.next}</div>}
                {m.source && <div className="g-src">出典: {m.source}</div>}
              </div>
            </div>
          ))}
        </div>
      </>)}

      {(data.links || []).length > 0 && <div className="g-links">元の資料: {data.links.map((l) => <code key={l}>{l}</code>)}</div>}
      {data.file && <div className="g-src">このページの元: {data.file}</div>}
    </section>
  );
}

// 分析のエクスポート(2026-12-08 社長): 期間を選んで押すと、秘書ハブが数字を集め、データ分析部が分析して Excel にする
function ExportBox({ account, accountLabel, notify }) {
  const today = new Date();
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const [start, setStart] = useState(iso(new Date(today.getFullYear(), today.getMonth(), 1)));
  const [end, setEnd] = useState(iso(today));
  const [job, setJob] = useState(null); // {id, status, posts, counts}
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!job || job.status === "done" || job.status === "error") return;
    const t = setInterval(async () => {
      try {
        const s = await getAnalysisExport(job.id);
        if (s.status !== "running") setJob((j) => ({ ...j, status: s.analysis ? "done" : "error" }));
      } catch (e) { /* 次の回に見る */ }
    }, 5000);
    return () => clearInterval(t);
  }, [job]);
  const go = async () => {
    setBusy(true);
    try {
      const r = await startAnalysisExport(account, start, end);
      setJob({ ...r, status: "running" });
    } catch (e) { notify?.(e.message, "error"); }
    setBusy(false);
  };
  const copyMuse = async () => {
    try {
      const { text } = await getAnalysisMuse(job.id);
      await navigator.clipboard.writeText(text);
      notify?.("Muse に貼る文をコピーしました", "ok");
    } catch (e) { notify?.(e.message, "error"); }
  };
  const xlsx = job && `/api/analysis/export/${encodeURIComponent(job.id)}/xlsx`;
  return (
    <section className="card g-block g-export">
      <div className="card-head"><h3>分析をエクスポート</h3><span className="muted small">{accountLabel}・月と週の目標・今の達成率・投稿の一覧(当社 / Muse など)・分析結果を Excel に</span></div>
      <div className="g-ex-row">
        <label>から <input type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)} /></label>
        <label>まで <input type="date" value={end} min={start} onChange={(e) => setEnd(e.target.value)} /></label>
        <button className="btn primary" disabled={busy || job?.status === "running" || !start || !end} onClick={go}>エクスポート</button>
      </div>
      {job && (
        <div className="g-ex-st">
          <p className="small">投稿 {job.posts}本({Object.entries(job.counts || {}).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join("・") || "なし"})。
            {job.status === "running" && " データ分析部が分析しています(数分かかります)…"}
            {job.status === "done" && " 分析ができました。"}
            {job.status === "error" && " データ分析部の分析が止まりました。数字の集計だけで書き出せます。"}</p>
          {job.status !== "running" && (
            <div className="g-ex-row">
              <a className="btn primary" href={xlsx} download>Excel をダウンロード</a>
              <button className="btn" onClick={copyMuse}>Muse に貼る文をコピー</button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

export default function Goals({ notify }) {
  const [sel, setSel] = useState({ month: "", week: "" });
  const [acc, setAcc] = useState("main");
  const [d, setD] = useState(null);
  useEffect(() => {
    getGoals(sel.month, sel.week, acc).then(setD).catch((e) => notify?.(e.message, "error"));
  }, [sel.month, sel.week, acc]);
  if (!d) return <div className="muted">読み込み中…</div>;
  const goMonth = (m) => setSel({ month: m, week: "" });
  const accLabel = (d.accounts.find((a) => a.id === d.account) || {}).label || "";
  return (
    <div className="goals">
      <div className="g-bar">
        <div className="g-acc" role="tablist" aria-label="アカウントを選ぶ">
          {d.accounts.map((a) => (
            <button key={a.id} role="tab" aria-selected={a.id === d.account} className={`g-acc-b ${a.id === d.account ? "on" : ""}`}
                    onClick={() => { setAcc(a.id); setSel({ month: d.month, week: d.week }); }}>{a.label}</button>
          ))}
        </div>
        <div className="g-sel">
          <button className="btn sm" onClick={() => goMonth(shiftMonth(d.month, -1))} aria-label="前の月">‹</button>
          <select value={d.month} onChange={(e) => goMonth(e.target.value)} aria-label="月を選ぶ">
            {[...new Set([...d.months, shiftMonth(d.current_month, -1), d.month])].sort().map((m) => <option key={m} value={m}>{monthLabel(m)}</option>)}
          </select>
          <button className="btn sm" onClick={() => goMonth(shiftMonth(d.month, 1))} aria-label="次の月">›</button>
          {d.month !== d.current_month && <button className="btn sm ghost" onClick={() => setSel({ month: "", week: "" })}>今月へ</button>}
        </div>
        <div className="g-weeks" role="tablist" aria-label="週を選ぶ">
          {d.weeks.map((w) => (
            <button key={w.id} role="tab" aria-selected={w.id === d.week} className={`g-wk ${w.id === d.week ? "on" : ""} ${w.has ? "" : "empty"}`}
                    onClick={() => setSel({ month: d.month, week: w.id })}>
              <b>{weekLabel(w.id)}</b><span>{w.range}</span>{w.id === d.current_week && <i>今週</i>}
            </button>
          ))}
        </div>
      </div>

      <GoalBlock title={`${accLabel}・${monthLabel(d.month)}の目標`} data={d.month_goals}
                 empty={d.account === "all" ? "全社の月の目標はありません(アカウントに付かない目標があるときだけ、月初の全体会議で決めます)。" : "この月の目標はまだ作られていません(月初の全体会議で経営戦略部が決めます。月初の会議より前に新しい月の週が来るときは、水曜に仮で立てます)。"} />
      <GoalBlock title={`${accLabel}・${weekLabel(d.week)}(${d.week_range.replace(/\d{4}-/g, "").replace(/-/g, "/")})の目標`} data={d.week_goals}
                 empty={d.account === "all" ? "全社の週の目標はありません。" : "この週の目標はまだ作られていません(前の週の水曜 9:00 に経営戦略部が立て、10:00 からの翌週分の投稿づくりはそれを読んでから始めます。実績は金曜の振り返り会議で書きます)。"} />

      <ExportBox account={d.account} accountLabel={accLabel} notify={notify} />

      <section className="card g-block">
        <div className="card-head"><h3>この週に判定する施策</h3><span className="muted small">data/improvements.md の確認日・判定日がこの週のもの</span></div>
        {d.improvements_due.length === 0 ? <p className="muted small">ありません。</p> : d.improvements_due.map((m, i) => (
          <div key={i} className={`g-imp ${m.stopped ? "stopped" : ""}`}>
            <div className="g-imp-h"><span className="chip2 g-wait">{m.account}</span>{m.stopped && <span className="chip2 g-off">停止</span>}<span className="muted small">判定 {m.due.join("・")}</span></div>
            <div className="g-imp-t">{m.text}</div>
          </div>
        ))}
      </section>
    </div>
  );
}
