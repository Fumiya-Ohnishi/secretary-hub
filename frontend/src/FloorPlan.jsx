import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { getKnowledge, getMeetings, startMeeting } from "./api.js";
import { stillStopped } from "./stopped.js";

/* フロア図(平面): いま会社がどう動いているかを確かめる画面
 * ・部屋ごとの看板(状態・今の仕事・進み具合・止まっている)
 * ・仕事の流れ: 作業中の仕事だけ、同じ親タスクの前の工程の部署 → 今の部署(書類が流れる)、今の部署 → 次の工程の部署(点線)を引く
 *   (2026-12-07 社長「流れが無いはずの所に線があり、線が動いていない」: 決まった5部署を常につないでいたのをやめた)
 * ・社員を押すと名刺(性格・今していること・実績・この部署に頼む) */

const ORDER = ["秘書室", "経営戦略部", "収益化部", "企画編集部", "ライティング部", "デザイン部", "画像制作部", "映像制作部",
  "SNS運用部", "品質管理部", "データ分析部", "経理・税務部", "広報部", "人事部"];
const COLORS = { 秘書室: "#9aa0f5", 経営戦略部: "#5aa7e8", 収益化部: "#e8b84e", 企画編集部: "#e58a5e", ライティング部: "#c690de", デザイン部: "#ec7fa3",
  画像制作部: "#4fc7b2", 映像制作部: "#8090f2", SNS運用部: "#4bb6e6", 品質管理部: "#e86e6e", データ分析部: "#7cc977",
  経理・税務部: "#d0b25c", 広報部: "#f08ac0", 人事部: "#6cc3a8" };
const hash = (s) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);
const AV = ["#8e95f2", "#e86e6e", "#4fc7b2", "#e8b84e", "#c690de", "#4bb6e6", "#7cc977", "#f08aa8"];
const full = (j) => j.department_full || `${j.department}部`;
const cut = (t, n) => (t && t.length > n ? t.slice(0, n) + "…" : t || "");

function deptState(data) {
  const job = {}, stop = {}, day = Date.now() - 864e5;
  for (const j of [...(data.jobs || [])].reverse()) {
    const d = full(j);
    if (j.status === "running") {
      const acts = j.activity || [];
      job[d] = { title: j.title, done: acts.filter((a) => a.status === "done").length, total: Math.max(acts.length, 1) };
      delete stop[d];
    } else if (stillStopped(j, data.jobs) && new Date(j.finished || j.started).getTime() > day) stop[d] = { title: j.title, why: (j.output || "").includes("制限時間") ? "制限時間" : "" };
    else if (j.status === "done") delete stop[d];
  }
  return { job, stop };
}

function records(data) {
  const rec = {};
  for (const j of data.jobs || []) for (const a of j.activity || []) {
    const r = (rec[a.agent] = rec[a.agent] || { done: 0, err: 0, last: null });
    if (a.status === "done") r.done++; if (a.status === "error") r.err++;
    if (!r.last || (a.started || "") > (r.last.started || "")) r.last = { desc: a.desc, started: a.started };
  }
  return rec;
}

function NameCard({ m, dept, st, rec, onClose, onOpenDept }) {
  const r = rec || { done: 0, err: 0 };
  const rate = r.done + r.err ? Math.round((r.err / (r.done + r.err)) * 100) : 0;
  return (
    <div className="office-card" role="dialog" aria-label={`${m.title}の名刺`}>
      <button className="office-card-x" onClick={onClose} aria-label="閉じる">×</button>
      <div className="oc-top"><div className="oc-ph" style={{ background: COLORS[dept] || "#8e95f2" }}>{(m.title || "?").slice(0, 1)}</div>
        <div><div className="oc-nm">{m.title}{m.boss ? "(上司)" : ""}</div><div className="oc-rl">{dept} ・ {m.name}</div></div></div>
      {m.persona && <div className="oc-pers">性格:{m.persona}</div>}
      <div className="oc-now">いま:<b className={st?.state === "working" ? "on" : ""}>{st?.state === "working" ? st.desc : "待機中"}</b>{st?.job && <div className="muted small">作業:{st.job}</div>}</div>
      <div className="oc-kp"><div><b>{r.done}</b><span>終えた担当</span></div><div><b>{r.err}</b><span>止まった</span></div><div><b>{rate}%</b><span>止まった割合</span></div></div>
      {r.last && <div className="muted small oc-last">最近:{r.last.desc}</div>}
      <div className="oc-btns"><button className="btn sm primary" onClick={() => onOpenDept(dept)}>この部署に頼む</button></div>
      {m.description && <div className="muted small oc-desc">{m.description}</div>}
    </div>
  );
}

export default function FloorPlan({ data, onOpenDept, focusName, onOpenLibrary }) {
  const [lib, setLib] = useState(null);
  const [mt, setMt] = useState(null);
  const [mtOpen, setMtOpen] = useState(false);
  const [topic, setTopic] = useState("");
  useEffect(() => { getKnowledge().then(setLib).catch(() => {}); }, []);
  useEffect(() => { const l = () => getMeetings().then(setMt).catch(() => {}); l(); const id = setInterval(l, 4000); return () => clearInterval(id); }, []);
  const hold = async (kind) => { try { await startMeeting(kind, topic); setTopic(""); getMeetings().then(setMt); } catch (e) {} };
  const [card, setCard] = useState(focusName || null);
  const wrap = useRef(null), refs = useRef({});
  const { job, stop } = useMemo(() => deptState(data), [data]);
  const rec = useMemo(() => records(data), [data]);
  const depts = ORDER.filter((d) => data.departments[d]).concat(Object.keys(data.departments).filter((d) => !ORDER.includes(d)));
  const info = Object.fromEntries(depts.flatMap((d) => data.departments[d].map((m) => [m.name, { m, d }])));

  // 流れの線: 作業中の仕事の「前の工程 → 今」「今 → 次の工程」だけ
  const flows = useMemo(() => {
    const out = [], seen = new Set();
    for (const j of data.jobs || []) {
      if (j.status !== "running") continue;
      const here = full(j);
      const add = (a, b, live) => { const k = `${a}>${b}`; if (a && b && a !== b && !seen.has(k)) { seen.add(k); out.push({ a, b, live }); } };
      add(j.flow_from, here, true);
      add(here, j.flow_to, false);
    }
    return out;
  }, [data]);
  const [boxes, setBoxes] = useState({});
  useLayoutEffect(() => {
    const measure = () => {
      const box = wrap.current?.getBoundingClientRect(); if (!box) return;
      const b = {};
      for (const [d, el] of Object.entries(refs.current)) {
        const r = el?.getBoundingClientRect(); if (r) b[d] = { x: r.left - box.left, y: r.top - box.top, w: r.width, h: r.height };
      }
      setBoxes(b);
    };
    measure();
    const ro = new ResizeObserver(measure);
    if (wrap.current) ro.observe(wrap.current);
    Object.values(refs.current).forEach((el) => el && ro.observe(el));  // 部屋の高さが変わっても測り直す
    return () => ro.disconnect();
  }, [depts.length, flows.length]);
  // 受け渡しの線は部屋の上を斜めに横切らず、部屋と部屋のすき間(通路)を通す(2026-12-07 社長「手紙が要素の下を通っていてへん」)
  const lineOf = (a, b) => {
    const A = boxes[a], B = boxes[b]; if (!A || !B) return null;
    const all = Object.values(boxes);
    const cx = (r) => r.x + r.w / 2, cy = (r) => r.y + r.h / 2;
    const rows = [...new Set(all.map((r) => Math.round(r.y)))].sort((p, q) => p - q);
    const cols = [...new Set(all.map((r) => Math.round(r.x)))].sort((p, q) => p - q);
    const W = all[0].w, rowBottom = (y) => Math.max(...all.filter((r) => Math.round(r.y) === y).map((r) => r.y + r.h));
    // 縦の通路(列のすき間)の x。一番左の列の左・一番右の列の右も通路にする
    const colGaps = [cols[0] - 9, ...cols.slice(1).map((x, i) => (cols[i] + W + x) / 2), cols[cols.length - 1] + W + 9];
    // 横の通路(行のすき間)の y: その行の上・下
    const gapAbove = (y) => { const i = rows.indexOf(y); return i > 0 ? (rowBottom(rows[i - 1]) + y) / 2 : y - 12; };
    const gapBelow = (y) => { const i = rows.indexOf(y); return i < rows.length - 1 ? (rowBottom(y) + rows[i + 1]) / 2 : rowBottom(y) + 12; };
    const ra = rows.indexOf(Math.round(A.y)), rb = rows.indexOf(Math.round(B.y));
    const ca = cols.indexOf(Math.round(A.x)), cb = cols.indexOf(Math.round(B.x));
    const pts = [];
    if (ra === rb && Math.abs(ca - cb) === 1) { // 同じ行のとなり: 横にまっすぐ
      const y = cy(A), dir = cb > ca ? 1 : -1;
      pts.push([dir > 0 ? A.x + A.w : A.x, y], [dir > 0 ? B.x - 6 : B.x + B.w + 6, y]);
    } else if (ra === rb) { // 同じ行で離れている: 上の通路を回る
      const gy = gapAbove(Math.round(A.y));
      pts.push([cx(A), A.y], [cx(A), gy], [cx(B), gy], [cx(B), B.y - 6]);
    } else {
      const down = rb > ra;
      const y1 = down ? gapBelow(Math.round(A.y)) : gapAbove(Math.round(A.y));
      const y2 = down ? gapAbove(Math.round(B.y)) : gapBelow(Math.round(B.y));
      const end = down ? B.y - 6 : B.y + B.h + 6;
      pts.push([cx(A), down ? A.y + A.h : A.y], [cx(A), y1]);
      if (Math.abs(ra - rb) > 1) { // 間に行がある: 縦の通路を通る
        const lo = Math.min(cx(A), cx(B)), hi = Math.max(cx(A), cx(B));
        const inside = colGaps.filter((x) => x > lo && x < hi);
        const gx = (inside.length ? inside : colGaps).reduce((p, q) => (Math.abs(q - cx(B)) < Math.abs(p - cx(B)) ? q : p));
        pts.push([gx, y1], [gx, y2]);
      }
      pts.push([cx(B), y2], [cx(B), end]);
    }
    return "M" + pts.map(([x, y]) => `${Math.round(x)},${Math.round(y)}`).join(" L");
  };

  const counts = { run: 0, stop: 0, idle: 0 };
  depts.forEach((d) => { const s = job[d] ? "run" : stop[d] ? "stop" : (data.departments[d].some((m) => data.members[m.name]?.state === "working") ? "run" : "idle"); counts[s]++; });
  const sel = card && info[card];

  return (
    <div className="floor-wrap" ref={wrap}>
      <div className="fp-stat">
        <span><i className="dot run" />作業中 <b>{counts.run}</b></span>
        <span><i className="dot stop" />止まっている <b>{counts.stop}</b></span>
        <span><i className="dot idle" />待機 <b>{counts.idle}</b></span>
        <span className="muted small">部屋を押すと部署の画面 ・ 社員を押すと名刺</span>
      </div>
      <svg className="fp-flow" width="100%" height="100%" aria-hidden="true">
        <defs><marker id="fp-ar" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6" fill="var(--accent)" /></marker></defs>
        {flows.map(({ a, b, live }) => {
          const d = lineOf(a, b); if (!d) return null;
          return (
            <g key={`${a}>${b}`} className={live ? "live" : "next"}>
              <title>{live ? `${a} → ${b}(受け渡し済み・作業中)` : `${a} → ${b}(次の工程)`}</title>
              <path d={d} className="fp-line" markerEnd="url(#fp-ar)" />
              {live && <rect className="fp-doc" width="14" height="18" x="-7" y="-9" rx="2"><animateMotion dur="2.6s" repeatCount="indefinite" path={d} /></rect>}
            </g>
          );
        })}
      </svg>
      <div className="fp-grid">
        {depts.map((d) => {
          const ms = data.departments[d], j = job[d], s = stop[d];
          const working = ms.filter((m) => data.members[m.name]?.state === "working");
          const state = j || working.length ? "run" : s ? "stop" : "idle";
          return (
            <section key={d} ref={(el) => (refs.current[d] = el)} className={`fp-room ${state}`} style={{ "--rc": COLORS[d] || "#8e95f2" }}>
              <button className="fp-sign" onClick={() => onOpenDept(d)} title="部署の画面を開く">
                <span className="fp-n">{d}<em className={`fp-st ${state}`}>{{ run: "作業中", stop: "止まっています", idle: "待機" }[state]}</em></span>
                <span className="fp-w">{j ? j.title : s ? `${s.title}${s.why ? "(制限時間)" : ""}` : working.length ? working[0].title + "が作業中" : "待機中"}</span>
                {j && <span className="fp-prog"><i style={{ width: `${Math.max(8, (j.done / j.total) * 100)}%` }} /></span>}
              </button>
              <div className="fp-desks">
                {ms.map((m) => {
                  const st = data.members[m.name], on = st?.state === "working";
                  return (
                    <button key={m.name} className={`fp-seat ${on ? "on" : ""} ${card === m.name ? "sel" : ""}`} onClick={() => setCard(m.name)} title={`${m.title}${on ? `:${st.desc}` : ""}`}>
                      <span className="fp-desk" />
                      <span className="fp-av" style={{ background: AV[hash(m.name) % AV.length] }}>{m.boss ? "★" : m.title.slice(0, 1)}</span>
                      {on && <span className="fp-bub">{cut(st.desc, 12)}</span>}
                    </button>
                  );
                })}
              </div>
            </section>
          );
        })}
        {mt && (() => {
          const live = mt.running[0];
          return (
            <section className={`fp-room meet ${live ? "run" : "idle"}`} style={{ "--rc": "#f3b562" }}>
              <button className="fp-sign" onClick={() => setMtOpen(!mtOpen)} title="会議室を開く">
                <span className="fp-n">会議室<em className={`fp-st ${live ? "run" : "idle"}`}>{live ? "会議中" : "空き"}</em></span>
                <span className="fp-w">{live ? live.title : mt.minutes[0] ? `前回:${mt.minutes[0].title}` : "企画会議=月 ・ 振り返り=金 ・ 全体=月初"}</span>
              </button>
              {live ? (
                <div className="fp-talk" aria-live="polite">
                  {(live.activity || []).slice(-4).map((a, i) => <div key={i} className={a.status}><b>{info[a.agent]?.m.title || a.agent}</b> {cut(a.desc, 30)}</div>)}
                  {!(live.activity || []).length && <div className="muted small">参加者を集めています…</div>}
                </div>
              ) : (
                <div className="fp-table" aria-hidden="true"><i /><span /><span /><span /><span /><span /><span /></div>
              )}
              {mtOpen && (
                <div className="fp-meet-panel">
                  {live && <div className="fp-meet-log">{(live.log || []).slice(-6).map((l, i) => <p key={i}>{l}</p>)}</div>}
                  <div className="fp-meet-start">
                    <input value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="議題(臨時会議)" aria-label="議題" />
                    <button className="btn sm" disabled={!!live} onClick={() => hold(topic ? "adhoc" : "planning")}>{topic ? "臨時会議を開く" : "企画会議を開く"}</button>
                    <button className="btn sm ghost" disabled={!!live} onClick={() => hold("review")}>振り返り会議</button>
                  </div>
                  <div className="fp-minutes">
                    {mt.minutes.slice(0, 5).map((m) => (
                      <div key={m.file} className="fp-min">
                        <b>{m.title}</b>{m.notion ? <a href={m.notion} target="_blank" rel="noreferrer">Notion で見る ›</a> : <span className="muted small">Notion へ反映待ち</span>}
                        {m.decisions.slice(0, 2).map((d, i) => <div key={i} className="muted small">・{d}</div>)}
                      </div>
                    ))}
                    {!mt.minutes.length && <div className="muted small">まだ議事録はありません。</div>}
                  </div>
                </div>
              )}
            </section>
          );
        })()}
        {lib && (
          <section className="fp-room lib" style={{ "--rc": "#c9a77c" }}>
            <button className="fp-sign" onClick={onOpenLibrary} title="資料室を開く">
              <span className="fp-n">資料室<em className={`fp-st ${lib.prefs.pending.length ? "stop" : "idle"}`}>{lib.prefs.pending.length ? `確認待ち ${lib.prefs.pending.length}` : "知見の棚"}</em></span>
              <span className="fp-w">作業の前に、ここで過去の失敗と社長の好みを確認</span>
            </button>
            <button className="fp-shelves" onClick={onOpenLibrary}>
              {lib.shelves.map((s) => <span key={s.key} className="fp-book"><i style={{ height: `${Math.min(100, 20 + s.count)}%` }} /><em>{s.name}</em><b>{s.count}</b></span>)}
            </button>
            {lib.recent_lessons[0] && <div className="fp-lib-new muted small">最新:{cut(lib.recent_lessons[0], 46)}</div>}
          </section>
        )}
      </div>
      {sel && <NameCard m={sel.m} dept={sel.d} st={data.members[card]} rec={rec[card]} onClose={() => setCard(null)} onOpenDept={onOpenDept} />}
    </div>
  );
}
