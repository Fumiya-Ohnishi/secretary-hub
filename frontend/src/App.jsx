import React, { useCallback, useEffect, useRef, useState } from "react";
import { chatStream } from "./api.js";
import { getHealth, getSummary, sendChat, decideTask, getBriefing, approveWeek, setScheduler, runCheckNow, runNewsFlash,
         readNotifications, decideRule } from "./api.js";
import { useSpeechInput, useSpeechOutput, stripTone } from "./speech.js";
import Live2DStage, { VIEWS } from "./Live2DStage.jsx";
import VideoSena from "./VideoSena.jsx";
import Workspace from "./Workspace.jsx";
import ApprovalCard from "./ApprovalCard.jsx";
import { PostingAssistant, SearchPalette, Diagnostics, useHotkeys } from "./Extras.jsx";

const FACES = { normal: "faces/normal.jpg", pleased: "faces/pleased.jpg", thinking: "faces/thinking.jpg", pouty: "faces/pouty.jpg" };
// 直らないマイクのエラー(ハンズフリーを止める)。network は一時的なことが多いので、少し待って聞き直す
const FATAL_MIC = ["not-allowed", "service-not-allowed", "audio-capture"];
const PANEL_TABS = ["home", "content", "tasks", "docs", "jobs", "chat"];
const LOG_KEY = "hub-log";

function load(key, fallback) {
  try { const v = localStorage.getItem(key); return v == null ? fallback : JSON.parse(v); } catch (e) { return fallback; }
}
function save(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) {}
}

/** 秘書のセリフを1文字ずつ表示する */
function Typewriter({ text, instant }) {
  const [n, setN] = useState(0);
  useEffect(() => {
    setN(instant ? text.length : 0);
    if (!text || instant) return;
    const id = setInterval(() => setN((v) => (v >= text.length ? (clearInterval(id), v) : v + 1)), 28);
    return () => clearInterval(id);
  }, [text]);
  return <>{text.slice(0, n)}<span className="caret" style={{ opacity: n < text.length ? 1 : 0 }} /></>;
}

function greeting(summary, name) {
  const h = new Date().getHours();
  const hello = h < 11 ? "おはようございます" : h < 18 ? "お疲れさまです" : "こんばんは";
  if (!summary) return `${hello}、社長。${name}です。`;
  const appr = summary.tasks.filter((t) => t.status === "承認待ち" || t.status === "確認待ち").length;
  const today = new Date().toISOString().slice(0, 10);
  const late = summary.tasks.filter((t) => t.due && t.due.slice(0, 10) < today && !["完了", "承認済み"].includes(t.status)).length;
  const parts = [`今月の収益は${summary.revenue.month_total.toLocaleString()}円です`];
  parts.push(appr ? `確認・承認待ちが${appr}件あります` : "確認・承認待ちはありません");
  if (late) parts.push(`期限切れが${late}件です`);
  return `${hello}、社長。${parts.join("、")}。ご用件をどうぞ。`;
}

/** 投稿セットの承認カード(全部承認 / 中身を見る / あとで) */
function ContentApprovalCard({ info, busy, onApproveAll, onOpen, onClose }) {
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal approval-card" role="dialog" aria-label="投稿セットの承認" onClick={(e) => e.stopPropagation()}>
        <div className="ac-label">社長の判断 ・ 投稿セット</div>
        <div className="ac-title"><span className="tid">{info.week}</span>{info.theme || "今週の投稿"}</div>
        <p className="ac-note">承認待ちの投稿が {info.count}件あります。中身(台本・キャプション・画像)は投稿タブで確認できます。
          承認したものだけを、社長が投稿に使います。</p>
        <div className="ac-actions">
          <button className="btn ghost" onClick={onClose}>あとで</button>
          <button className="btn" onClick={onOpen}>中身を見る</button>
          <button className="btn primary" disabled={busy} onClick={onApproveAll}>全部承認する</button>
        </div>
        <div className="ac-voice">🎙 声でも決められます:「はい」で全部承認 /「中身を見せて」/「あとで」</div>
      </div>
    </div>
  );
}

/** ルール追加の提案(修正ログから)。承認すると learned_rules.md に1行追加 */
function RuleCard({ proposal, busy, onDecide, onClose }) {
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal approval-card" role="dialog" aria-label="ルール追加の提案" onClick={(e) => e.stopPropagation()}>
        <div className="ac-label">社長の判断 ・ ルール追加の提案</div>
        <div className="ac-title">{proposal.rule}</div>
        <p className="ac-note">理由:{proposal.reason}{"\n"}承認すると、全部署が作業前に読む「過去の失敗から学んだルール」に追加します。</p>
        <div className="ac-actions">
          <button className="btn ghost" onClick={onClose}>あとで</button>
          <button className="btn" disabled={busy} onClick={() => onDecide(false)}>追加しない</button>
          <button className="btn primary" disabled={busy} onClick={() => onDecide(true)}>ルールに追加する</button>
        </div>
        <div className="ac-voice">🎙 声でも決められます:「はい」で追加 /「いらない」/「あとで」</div>
      </div>
    </div>
  );
}

const NO_IDLE_NUDGE = true;

export default function App() {
  const [ruleCard, setRuleCard] = useState(null);
  const [streamText, setStreamText] = useState(null);
  const [posting, setPosting] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [diagOpen, setDiagOpen] = useState(false);
  const [wakeWord, setWakeWord] = useState(() => load("hub-wake", false));
  const lastActivity = useRef(Date.now());
  const nudges = useRef(0);
  const [instantLine, setInstantLine] = useState(false);
  const seenNotes = useRef(new Set());
  const [log, setLog] = useState(() => load(LOG_KEY, []));
  const [week, setWeek] = useState(null);
  const [contentApproval, setContentApproval] = useState(null);
  const pendingSpeech = useRef(null);
  const [line, setLine] = useState("");
  const [mood, setMood] = useState("normal");
  const [busy, setBusy] = useState(false);
  const [input, setInput] = useState("");
  const [heard, setHeard] = useState("");
  const [summary, setSummary] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [health, setHealth] = useState(null);
  const [tab, setTab] = useState("home");
  const [taskFilter, setTaskFilter] = useState("未完了");
  const [docId, setDocId] = useState(null);
  const [focusTask, setFocusTask] = useState(null);
  const [approval, setApproval] = useState(null);
  const [deciding, setDeciding] = useState(false);
  const [handsFree, setHandsFree] = useState(() => load("hub-handsfree", false));
  const [senaView, setSenaView] = useState(() => load("hub-sena-view2", "video")); // 2026-12-07 社長: 動画のセナを標準に
  // デザイン: 標準 / 近未来(HUD 風)。html の data-look に入れて CSS で切り替える
  const [look, setLook] = useState(() => load("hub-look", "standard"));
  useEffect(() => { document.documentElement.dataset.look = look; save("hub-look", look); }, [look]);
  const chooseView = (v) => { setSenaView(v); save("hub-sena-view2", v); };
  const [muted, setMuted] = useState(() => load("hub-muted", false));
  const [settingsOpen, setSettingsOpen] = useState(false);
  const settingsRef = useRef(null);
  // 設定は、外をクリックしたときだけ閉じる(声の一覧を開いている間に閉じないように)
  useEffect(() => {
    if (!settingsOpen) return;
    const close = (e) => { if (settingsRef.current && !settingsRef.current.contains(e.target)) setSettingsOpen(false); };
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, [settingsOpen]);
  const [toasts, setToasts] = useState([]);
  const [live2dFailed, setLive2dFailed] = useState(false);
  const logRef = useRef(null);
  const jobsRef = useRef([]);
  const submitRef = useRef(null);

  const tts = useSpeechOutput();
  const name = health?.secretary || "セナ";
  const wakeNames = [name, "セナ", "せな", "瀬名", "SENA"];
  const wakeRef = useRef(wakeWord); wakeRef.current = wakeWord;
  const handsFreeRef = useRef(false);
  const netErrors = useRef(0);
  const [micRetry, setMicRetry] = useState(0);
  const anyCardRef = useRef(false);

  const notify = useCallback((text, kind = "info") => {
    const id = Math.random();
    setToasts((t) => [...t, { id, text, kind }]);
    // 「仕上がりました」(親タスクの完了の報告)は、社長が閉じるまで出しておく(2026-11-20 社長「親が完了しても報告がない」)
    if (kind !== "done") setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);

  const say = useCallback((raw, m = "normal", speakIt = true) => {
    const text = stripTone(raw);
    setInstantLine(false);
    setLine(text);
    setMood(m);
    setLog((l) => [...l, { role: "ai", text }]);
    if (speakIt && !load("hub-muted", false)) tts.speak(raw);
  }, [tts]);

  const { recording, supported, unsupportedReason, start: startRec, stop: stopRec } = useSpeechInput(
    (final, interim) => {
      if (final) {
        setHeard("");
        netErrors.current = 0;
        lastActivity.current = Date.now();
        // 呼びかけモード: ハンズフリー中は「セナ」と呼ばれたときだけ反応する
        if (wakeRef.current && handsFreeRef.current && !anyCardRef.current) {
          const re = new RegExp(`(${wakeNames.join("|")})[、,。\\s]*`, "i");
          if (!re.test(final)) return;
          final = final.replace(re, "").trim() || "はい";
        }
        submitRef.current?.(final);
      } else setHeard(interim || "");
    },
    (msg, code) => {
      setHeard("");
      if (FATAL_MIC.includes(code)) { setHandsFree(false); save("hub-handsfree", false); if (msg) notify("🎙 " + msg, "error"); return; }
      // 一時的なエラー(network・no-speech など)は、ハンズフリー中なら少し待って聞き直す
      if (code === "network") {
        netErrors.current += 1;
        if (netErrors.current === 3 && msg) notify("🎙 " + msg, "error");
      }
      if (handsFreeRef.current) setTimeout(() => setMicRetry((n) => n + 1), code === "network" ? 3000 : 400);
    },
  );

  /* ---------- 会社データの取得と、部署の作業の完了通知 ---------- */
  const refresh = useCallback(async () => {
    try {
      const s = await getSummary();
      setSummary(s);
      const prev = jobsRef.current;
      for (const j of s.jobs || []) {
        const before = prev.find((p) => p.id === j.id);
        // 途中の作業の「終わりました」は知らせない(2026-11-15 社長)。親タスクが全部終わったときだけ、秘書のお知らせ(仕上がりました)で伝える
        if (before && before.status === "running" && j.status === "error") {
          notify(`${j.department_full || j.department + "部"}「${j.title}」エラー(秘書がやり直しを判断します)`, "error");
        }
      }
      jobsRef.current = s.jobs || [];
      setJobs(s.jobs || []);
      // 定時チェックのお知らせ: 吹き出し+読み上げ+ブラウザの通知
      const fresh = (s.scheduler?.unread || []).filter((n) => !seenNotes.current.has(n.id));
      if (fresh.length) {
        fresh.forEach((n) => seenNotes.current.add(n.id));
        const last = fresh[fresh.length - 1];
        // 仕上がりました(親の完了)は1件ずつ全部、閉じるまで出す。それ以外は最後の1件だけ
        fresh.filter((n) => n.kind === "done").forEach((n) => notify(`✅ ${n.title}: ${n.text}`, "done"));
        if (last.kind !== "done") notify(`🔔 ${last.title}`, "info");
        say(last.text, "normal");
        try { if ("Notification" in window && Notification.permission === "granted" && document.hidden) new Notification(last.title, { body: last.text }); } catch (e) {}
        readNotifications(fresh.map((n) => n.id)).catch(() => {});
      }
      return s;
    } catch (e) { return null; }
  }, [notify, say]);

  useEffect(() => {
    getHealth().then(setHealth).catch(() => setHealth({ offline: true }));
    refresh().then(async (s) => {
      // 画面を開き直すたびに挨拶しない: 起動時の報告は、前に聞いてから3時間たつまでは出さない・話さない(AIの費用と、同じ言葉の繰り返しを防ぐ)
      const last = load("hub-briefed", null), fresh = !last || Date.now() - last.t > 3 * 3600e3;
      if (!fresh) { setLine(stripTone(last.text || greeting(s, name))); setMood(last.mood || "normal"); return; }
      let text = greeting(s, name), m = "normal";
      setLine(text);
      try {
        const b = await getBriefing();
        if (b.text) { text = b.text; m = b.mood || "normal"; setLine(stripTone(text)); setMood(m); }
      } catch (e) {}
      save("hub-briefed", { t: Date.now(), text, mood: m });
      setLog((l) => [...l, { role: "sys", text: `── ${new Date().toLocaleString("ja-JP", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })} 起動 ──` }, { role: "ai", text: stripTone(text) }]);
      pendingSpeech.current = text; // ブラウザは操作の後でないと音を出せないので、最初のクリックで読み上げる
    });
    const speakPending = () => {
      const t = pendingSpeech.current;
      pendingSpeech.current = null;
      if (t && !load("hub-muted", false)) setTimeout(() => tts.speak(t), 150);
    };
    window.addEventListener("pointerdown", speakPending, { once: true });
    window.addEventListener("keydown", speakPending, { once: true });
  }, []);

  const running = jobs.some((j) => j.status === "running");
  useEffect(() => {
    const id = setInterval(refresh, running ? 6000 : 30000);
    return () => clearInterval(id);
  }, [running, refresh]);

  useEffect(() => { logRef.current?.scrollTo(0, 1e9); }, [log, tab]);
  useEffect(() => { save(LOG_KEY, log.slice(-60)); }, [log]);

  /* ---------- 承認・差し戻し(社長の操作) ---------- */
  const decide = async (decision, comment) => {
    if (!approval) return;
    setDeciding(true);
    try {
      const t = await decideTask(approval.key, decision, comment);
      setApproval(null);
      notify(`${t.id} を${decision === "approve" ? "承認しました" : "差し戻しました"}`, "ok");
      say(decision === "approve" ? `${t.id}、承認を記録しました。進めます。` : `${t.id}を差し戻しました。直して再提出します。`,
          decision === "approve" ? "pleased" : "normal");
      refresh();
    } catch (e) { notify(e.message, "error"); }
    setDeciding(false);
  };

  const decideRuleCard = async (approve, p = ruleCard) => {
    if (!p) return;
    setDeciding(true);
    try {
      await decideRule(p.id, approve);
      setRuleCard(null);
      notify(approve ? "ルールに追加しました" : "追加しないことにしました", "ok");
      say(approve ? `「${p.rule}」を、全部署が守るルールに追加しました。` : "承知しました。このルールは追加しません。", approve ? "pleased" : "normal");
      refresh();
    } catch (e) { notify(e.message, "error"); }
    setDeciding(false);
  };

  const toggleAuto = async () => {
    try {
      const r = await setScheduler({ auto: !summary?.scheduler?.auto });
      notify(r.auto ? `定時チェックをオンにしました(${r.times.join("・")})` : "定時チェックをオフにしました");
      if (r.auto && "Notification" in window && Notification.permission === "default") Notification.requestPermission();
      refresh();
    } catch (e) { notify(e.message, "error"); }
  };
  const checkNow = async () => {
    setSettingsOpen(false);
    setBusy(true); setMood("thinking");
    try { await runCheckNow(); await refresh(); } catch (e) { notify(e.message, "error"); }
    setBusy(false);
  };

  const newsFlashNow = async () => {
    setSettingsOpen(false);
    try { await runNewsFlash(); notify("速報チェックを頼みました。公式の更新情報を集めてから調べます", "info"); await refresh(); }
    catch (e) { notify(e.message, "error"); }
  };

  const approveContent = async () => {
    if (!contentApproval) return;
    setDeciding(true);
    try {
      const r = await approveWeek(contentApproval.week);
      setContentApproval(null);
      notify(`${r.week} の投稿 ${r.approved}件を承認しました`, "ok");
      say(`${r.week}の投稿を${r.approved}件、承認しました。投稿タブの「投稿しました」で、投稿済みを記録できます。`, "pleased");
      setWeek(r.week); setTab("content");
      refresh();
    } catch (e) { notify(e.message, "error"); }
    setDeciding(false);
  };

  /* ---------- 話しかける ---------- */
  const handleActions = (actions = []) => {
    for (const a of actions) {
      if (a.type === "show_panel" && PANEL_TABS.includes(a.panel)) setTab(a.panel);
      if (a.type === "open_doc") { setDocId(a.id); setTab("docs"); }
      if (a.type === "approval") setApproval(a.task);
      if (a.type === "job") setTab("jobs");
      if (a.type === "content") { setWeek(a.week); setTab("content"); }
      if (a.type === "content_approval") setContentApproval(a);
      if (a.type === "rule_approval") setRuleCard(a.proposal);
      if (a.type === "posting") setPosting(true);
    }
    if (actions.some((a) => ["refresh", "job", "approval"].includes(a.type))) refresh();
  };

  const submit = async (raw) => {
    const text = (raw || "").trim();
    if (!text || busy) return;
    lastActivity.current = Date.now(); nudges.current = 0;
    setInput("");
    pendingSpeech.current = null;
    if (ruleCard) {
      setLog((l) => [...l, { role: "user", text }]);
      if (/(いらない|不要|追加しない|却下|ダメ|だめ)/.test(text)) return decideRuleCard(false);
      if (/^(はい|承認|追加|ok|オッケー|オーケー|お願いします|いいよ|いいです|大丈夫)/i.test(text)) return decideRuleCard(true);
      if (/(あとで|後で|キャンセル|やめ|保留)/.test(text)) { setRuleCard(null); return say("承知しました。ホームに残しておきます。"); }
    }
    // 投稿セットの承認カード: 声の返事で確定(AI は介さない)
    if (contentApproval) {
      setLog((l) => [...l, { role: "user", text }]);
      if (/差し?戻|中身|見せ|確認/.test(text)) {
        setWeek(contentApproval.week); setTab("content"); setContentApproval(null);
        return say(/差し?戻/.test(text) ? "差し戻す投稿を開いて、理由を入れて「差し戻す」を押してください。" : "投稿タブに中身を出しました。");
      }
      if (/^(はい|承認|全部|ok|オッケー|オーケー|お願いします|いいよ|いいです|大丈夫)/i.test(text)) return approveContent();
      if (/(あとで|後で|キャンセル|やめ|保留)/.test(text)) { setContentApproval(null); return say("承知しました。あとで確認できるようにしておきます。"); }
    }
    // 承認カードが出ているときは、声の返事で確定できる(AI は介さず、社長の言葉で直接決める)
    if (approval) {
      setLog((l) => [...l, { role: "user", text }]);
      if (/差し?戻/.test(text)) return decide("reject", text.replace(/^.*?差し?戻し?て?(ください)?[、。,\s]*/, ""));
      // 「Bで承認」「B でお願い」「Bで」のように案を言ったら、その案をコメントに残して承認する
      const pick = text.replace(/[Ａ-Ｄ]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xFEE0)).match(/^\s*([A-Da-d])\s*(案)?\s*(で|に|が)/);
      if (pick) return decide("approve", `${pick[1].toUpperCase()} で進める(声: ${text})`);
      if (/^(はい|承認|ok|オッケー|オーケー|お願いします|いいよ|いいです|大丈夫)/i.test(text)) {
        const rest = text.replace(/^(はい|承認|ok|オッケー|オーケー|お願いします|いいよ|いいです|大丈夫)[、。,!!\s]*/i, "").trim();
        return decide("approve", rest);  // 「はい、表紙だけ直して」の後半はコメントとして残す
      }
      if (/(あとで|後で|キャンセル|やめ|保留)/.test(text)) { setApproval(null); return say("承知しました。あとで確認できるようにしておきます。"); }
    }
    const history = log.filter((m) => m.role !== "sys").slice(-16);
    setLog((l) => [...l, { role: "user", text }]);
    setBusy(true);
    setMood("thinking");
    // 返事は届いた先から表示し、1文ずつ読み上げる
    const muted = load("hub-muted", false);
    let got = "", seen = 0;
    setStreamText("");
    if (!muted) tts.streamStart();
    try {
      const res = await chatStream(text, history, (ev) => {
        if (ev.t === "text") { got += ev.v; setStreamText(stripTone(got)); if (!muted) tts.streamPush(ev.v); }
        if (ev.t === "actions") { handleActions(ev.v.slice(seen)); seen = ev.v.length; }
      });
      if (!muted) tts.streamEnd();
      setStreamText(null);
      setInstantLine(true);
      setLine(stripTone(res.reply));
      setMood(res.mood || "normal");
      setLog((l) => [...l, { role: "ai", text: stripTone(res.reply) }]);
      handleActions((res.actions || []).slice(seen));
    } catch (e) {
      tts.stop();
      setStreamText(null);
      try {
        const res = await sendChat(text, history);
        say(res.reply, res.mood || "normal");
        handleActions(res.actions);
      } catch (e2) {
        say("サーバーに接続できません。秘書ハブ(run_mac.command)が起動しているか確認してください。", "normal", false);
      }
    }
    setBusy(false);
  };
  submitRef.current = submit;

  /* ---------- ハンズフリー: 話し終わったら自動で聞き取りを再開 ---------- */
  useEffect(() => {
    if (!handsFree || !supported || tts.speaking || busy || recording || deciding) return;
    const id = setTimeout(startRec, 700);
    return () => clearTimeout(id);
  }, [handsFree, supported, tts.speaking, busy, recording, deciding, micRetry]);

  const toggleHandsFree = () => {
    const v = !handsFree;
    setHandsFree(v);
    save("hub-handsfree", v);
    if (!v) stopRec();
    notify(v ? "ハンズフリー: 話しかけるだけで会話が続きます" : "ハンズフリーを止めました");
  };
  const toggleMute = () => { const v = !muted; setMuted(v); save("hub-muted", v); if (v) tts.stop(); };
  const micClick = () => {
    if (tts.speaking) tts.stop();
    if (recording) stopRec(); else startRec();
  };

  handsFreeRef.current = handsFree;
  anyCardRef.current = !!(approval || contentApproval || ruleCard);

  const pickSearch = (r) => {
    setSearchOpen(false);
    if (r.kind === "task") { setFocusTask(r.key); setTaskFilter(["完了", "承認済み"].includes(r.status) ? "すべて" : "未完了"); setTab("tasks"); }
    if (r.kind === "post") { setWeek(r.week); setTab("content"); }
    if (r.kind === "doc") { setDocId(r.id); setTab("docs"); }
    if (r.kind === "job") setTab("jobs");
    if (r.kind === "chat") setTab("chat");
  };

  // キーボード: スペース長押しで聞き取り、⌘K で検索
  useHotkeys({
    onTalkStart: useCallback(() => { if (tts.speaking) tts.stop(); startRec(); }, [tts, startRec]),
    onTalkEnd: useCallback(() => stopRec(), [stopRec]),
    onSearch: useCallback(() => setSearchOpen(true), []),
    enabled: supported,
  });

  // しばらく操作がないと、判断待ちがあるときだけ秘書から声をかける(15分ごと・最大3回)
  useEffect(() => {
    const touch = () => { lastActivity.current = Date.now(); nudges.current = 0; };
    window.addEventListener("pointerdown", touch);
    window.addEventListener("keydown", touch);
    const id = setInterval(() => {
      // 2026-11-15 社長「無駄に喋らないで」: 手が空いたときの「判断待ちが○件」の声かけはしない(判断が要るものは朝のチェックと確認カードで伝える)
      if (NO_IDLE_NUDGE) return;
      if (document.hidden || busy || tts.speaking || nudges.current >= 3) return;
      if (Date.now() - lastActivity.current < 15 * 60 * 1000) return;
      const s = summary;
      if (!s) return;
      const appr = s.tasks.filter((t) => t.status === "承認待ち" || t.status === "確認待ち").length
        + (s.content_weeks || []).reduce((n, w) => n + (w.counts["承認待ち"] || 0), 0) + (s.rule_proposals || []).length;
      const posts = (s.content_weeks || []).reduce((n, w) => n + (w.counts["承認済み"] || 0), 0);
      const lines = [];
      if (appr) lines.push(`社長、判断待ちが${appr}件あります。お手すきのときにお願いします。`);
      if (posts) lines.push(`投稿待ちが${posts}件あります。「投稿を始める」でご案内しますね。`);
      if (!lines.length) return;
      nudges.current += 1;
      lastActivity.current = Date.now();
      say(lines[nudges.current % lines.length], "normal");
    }, 60 * 1000);
    return () => { clearInterval(id); window.removeEventListener("pointerdown", touch); window.removeEventListener("keydown", touch); };
  }, [summary, busy, tts.speaking, say]);

  const hour = new Date().getHours();
  const timeOfDay = hour < 5 ? "night" : hour < 10 ? "morning" : hour < 16 ? "day" : hour < 19 ? "evening" : "night";

  const appr = summary ? summary.tasks.filter((t) => t.status === "承認待ち" || t.status === "確認待ち").length : 0;
  const pills = [
    { label: health?.api_key_set ? "頭脳 OK" : "簡易モード", ok: !!health?.api_key_set, title: health?.api_key_set ? `Claude API(${health.model})` : "backend/.env に ANTHROPIC_API_KEY を入れると何でも頼めます" },
    { label: health?.notion ? "Notion 接続" : "Notion 未接続", ok: !!health?.notion, title: health?.notion ? "タスクと資料を Notion と同期中" : "資料タブに接続手順があります" },
    { label: health?.claude_cli ? "部署 OK" : "部署 未接続", ok: !!health?.claude_cli, title: "部署の作業は Claude Code(claude コマンド)で動きます" },
    { label: !health?.video_tools ? "動画の道具 …" : health.video_tools.ok ? "動画の道具 OK" : "動画の道具 ⚠", ok: !!health?.video_tools?.ok,
      title: health?.video_tools ? `ffmpeg: ${health.video_tools.ffmpeg || "なし"} / Node.js: ${health.video_tools.node || "なし"}(22以上が必要)` : "確認中" },
    { label: tts.engine === "voicevox" ? "VOICEVOX" : "ブラウザの声", ok: tts.engine === "voicevox", title: "VOICEVOX を起動すると自然な声になります" },
  ];

  const status = recording ? "listening" : busy ? "thinking" : tts.speaking ? "speaking" : "idle";
  const statusText = { listening: "聞いています…", thinking: "考えています…", speaking: "話しています", idle: handsFree ? "待機中(話しかけてください)" : "" }[status];

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo">◆</span>
          <div><div className="brand-name">AI会社 秘書室</div><div className="brand-sub">{new Date().toLocaleDateString("ja-JP", { month: "long", day: "numeric", weekday: "short" })}</div></div>
        </div>
        <div className="pills">
          {pills.map((p, i) => i === pills.length - 1
            ? <button key={p.label} className={`pill pill-btn ${p.ok ? "ok" : ""}`} title="声を変える" onClick={() => setSettingsOpen(true)}><i />{p.label} ▾</button>
            : <button key={p.label} className={`pill pill-btn ${p.ok ? "ok" : ""}`} title={`${p.title}(押すと接続の診断)`} onClick={() => setDiagOpen(true)}><i />{p.label}</button>)}
        </div>
        <div className="settings-wrap" ref={settingsRef}>
          <div className="look-switch" role="group" aria-label="画面のデザイン">
            <button className={look === "standard" ? "on" : ""} onClick={() => setLook("standard")} aria-pressed={look === "standard"}>標準</button>
            <button className={look === "future" ? "on" : ""} onClick={() => setLook("future")} aria-pressed={look === "future"}>近未来</button>
          </div>
          <button className="icon-btn wide" onClick={() => setSettingsOpen(!settingsOpen)} aria-label="声と設定">⚙ 声・設定</button>
          {settingsOpen && (
            <div className="settings">
              <div className="set-col">
                <span>声({tts.engine === "voicevox" ? "VOICEVOX" : "ブラウザの声 ・ VOICEVOX を起動すると自然な声になります"})</span>
                {tts.voices.length > 0 ? (
                  <select value={tts.voiceValue} onChange={(e) => tts.setVoice(e.target.value)}>
                    {tts.voices.map((v) => <option key={v.value} value={v.value}>{v.label}</option>)}
                  </select>
                ) : <span className="muted small">声の一覧を読み込み中…</span>}
                <button className="btn sm" onClick={() => tts.speak(`${name}です。この声でよろしいでしょうか。`)}>試しに話す</button>
              </div>
              <hr className="set-sep" />
              <label className="set-row"><span>読み上げ</span><input type="checkbox" checked={!muted} onChange={toggleMute} /></label>
              <label className="set-row"><span>定時チェック{summary?.scheduler ? `(${summary.scheduler.times.join("・")})` : ""}</span>
                <input type="checkbox" checked={!!summary?.scheduler?.auto} onChange={toggleAuto} /></label>
              <button className="btn sm" onClick={checkNow}>今すぐ確認してもらう</button>
              <button className="btn sm" onClick={newsFlashNow}>今すぐAIの新機能を調べてもらう(速報)</button>
              <label className="set-row"><span>ハンズフリー</span><input type="checkbox" checked={handsFree} onChange={toggleHandsFree} disabled={!supported} /></label>
              <label className="set-row"><span>呼びかけモード(「{name}、〜」のときだけ反応)</span>
                <input type="checkbox" checked={wakeWord} onChange={(e) => { setWakeWord(e.target.checked); save("hub-wake", e.target.checked); }} /></label>
              <button className="btn sm ghost" onClick={() => { setSettingsOpen(false); setDiagOpen(true); }}>接続の診断(ffmpeg・Node.js・ドライブなど)</button>
              <p className="muted small">キー操作: スペースを押している間だけ聞き取り / ⌘K(Ctrl+K)で検索 / Esc で閉じる</p>
              {!supported && <p className="muted small">{unsupportedReason}</p>}
            </div>
          )}
        </div>
      </header>

      <main className="layout">
        <section className={`stage-col ${status}`}>
          <div className="stage">
            <div className={`stage-bg ${timeOfDay}`} />
            {senaView === "video" ? <VideoSena mood={mood} speaking={tts.speaking} state={status} />
              : live2dFailed
              ? <img className="still" src={FACES[mood]} alt={name} draggable="false" />
              : <div className={senaView === "body" ? "l2d-hidden" : ""}><Live2DStage mood={mood} speaking={tts.speaking} levelRef={tts.levelRef} state={status} view={senaView === "body" ? "half" : senaView} onError={() => setLive2dFailed(true)} /></div>}
            {senaView === "body" && (
              <div className={`sena-body ${status}`} aria-label="セナ(全身)">
                <img src="/faces/full.png" alt="" draggable="false" />
              </div>
            )}
            <div className="view-switch" role="group" aria-label="セナの映し方">
              {[["video", { label: "動画" }], ...(!live2dFailed ? Object.entries(VIEWS) : []), ["body", { label: "全身" }]].map(([k, v]) => (
                <button key={k} className={senaView === k ? "on" : ""} onClick={() => chooseView(k)} aria-pressed={senaView === k}>{v.label}</button>
              ))}
            </div>
            <div className="nameplate"><span className="np-name">{name}</span><span className="np-role">統括秘書</span></div>
            {statusText && <div className={`state-chip ${status}`}><i />{statusText}</div>}
            <div className="dialogue" onClick={() => setTab("chat")}>
              {heard ? <div className="heard">「{heard}」</div>
                : streamText ? <>{streamText}<span className="caret" /></>
                : busy ? <div className="dots"><span /><span /><span /></div>
                : <Typewriter text={stripTone(line)} instant={instantLine} />}
            </div>
          </div>

          <div className="composer">
            <button className={`mic ${recording ? "rec" : ""}`} onClick={micClick} disabled={!supported}
                    title={supported ? "押して話す" : unsupportedReason} aria-label="話しかける">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 15a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-2.08A7 7 0 0 0 19 12h-2Z" /></svg>
            </button>
            <input value={input} placeholder={`${name}に話しかける / 入力して Enter`}
                   onChange={(e) => setInput(e.target.value)}
                   onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); submit(input); } }} />
            <button className="send" onClick={() => submit(input)} disabled={busy || !input.trim()} aria-label="送信">↑</button>
            <button className={`hf ${handsFree ? "on" : ""}`} onClick={toggleHandsFree} disabled={!supported}
                    title="ハンズフリー: 話しかけるだけで会話が続きます">{handsFree ? "ハンズフリー中" : "ハンズフリー"}</button>
          </div>
          <div className="quick">
            <button onClick={() => submit("今日の報告をして")}>今日の報告</button>
            <button onClick={() => submit("承認待ちを見せて")}>承認待ち{appr ? `(${appr})` : ""}</button>
            <button onClick={() => setPosting(true)}>投稿を始める</button>
            <button onClick={() => submit("今週の投稿を見せて")}>投稿</button>
            <button onClick={() => setSearchOpen(true)}>検索 ⌘K</button>
            <button onClick={() => submit("資料の一覧を見せて")}>資料</button>
          </div>
        </section>

        <Workspace tab={tab} setTab={setTab} summary={summary} jobs={jobs} health={health} log={log} logRef={logRef}
                   taskFilter={taskFilter} setTaskFilter={setTaskFilter} docId={docId} setDocId={setDocId}
                   focusTask={focusTask} setFocusTask={setFocusTask} onApprove={setApproval} onSay={submit}
                   refresh={refresh} notify={notify} week={week} setWeek={setWeek} onRule={setRuleCard} />
      </main>

      {posting && <PostingAssistant onClose={() => setPosting(false)} notify={notify} onDone={refresh} say={say} />}
      {searchOpen && <SearchPalette log={log} onClose={() => setSearchOpen(false)} onPick={pickSearch} />}
      {diagOpen && <Diagnostics onClose={() => setDiagOpen(false)} />}
      {ruleCard && <RuleCard proposal={ruleCard} busy={deciding} onDecide={(a) => decideRuleCard(a)} onClose={() => setRuleCard(null)} />}
      {contentApproval && (
        <ContentApprovalCard info={contentApproval} busy={deciding} onApproveAll={approveContent}
                             onOpen={() => { setWeek(contentApproval.week); setTab("content"); setContentApproval(null); }}
                             onClose={() => setContentApproval(null)} />
      )}
      {approval && (
        <ApprovalCard task={approval} busy={deciding} onDecide={decide} onClose={() => setApproval(null)}
                      onOpenDoc={(id) => { setDocId(id); setTab("docs"); setApproval(null); }} />
      )}
      <div className="toasts">{toasts.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`} onClick={() => t.kind === "done" && setToasts((x) => x.filter((y) => y.id !== t.id))}
             title={t.kind === "done" ? "押すと閉じます" : undefined}>{t.text}{t.kind === "done" && <span className="toast-x">×</span>}</div>))}</div>
    </div>
  );
}
