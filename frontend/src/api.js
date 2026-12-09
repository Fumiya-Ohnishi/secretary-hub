async function call(method, path, body) {
  const r = await fetch(path, {
    method,
    headers: body ? { "content-type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `通信エラー(${r.status})`);
  return data;
}

export const getHealth = () => call("GET", "/api/health");
export const getSummary = () => call("GET", "/api/company/summary");
export const sendChat = (message, history) => call("POST", "/api/chat", { message, history });

export const createTask = (task) => call("POST", "/api/tasks", task);
export const patchTask = (key, patch) => call("PATCH", `/api/tasks/${encodeURIComponent(key)}`, patch);
export const resumeTask = (key) => call("POST", `/api/tasks/${encodeURIComponent(key)}/resume`);
export const decideTask = (key, decision, comment = "") =>
  call("POST", `/api/tasks/${encodeURIComponent(key)}/decision`, { decision, comment });

export const getDocs = () => call("GET", "/api/docs");
export const getWorklog = (days = 60) => call("GET", `/api/worklog?days=${days}`);
export const getDocTree = () => call("GET", "/api/docs/tree");
export const getDoc = (id) => call("GET", `/api/docs/${encodeURIComponent(id)}`);

export const getJobs = () => call("GET", "/api/jobs");
export const getProgressBoard = () => call("GET", "/api/progress/board");
export const createJob = (job) => call("POST", "/api/jobs", job);

export const getBriefing = () => call("GET", "/api/briefing");
export const getContentWeeks = () => call("GET", "/api/content/weeks");
export const getContentWeek = (week, account, platform) => {
  const q = new URLSearchParams();
  if (account) q.set("account", account);
  if (platform) q.set("platform", platform);
  const qs = q.toString();
  return call("GET", `/api/content/weeks/${encodeURIComponent(week)}${qs ? `?${qs}` : ""}`);
};
export const decidePost = (path, decision, comment = "") => call("POST", "/api/content/decision", { path, decision, comment });
export const approveWeek = (week, account) => call("POST", `/api/content/weeks/${encodeURIComponent(week)}/approve${account ? `?account=${encodeURIComponent(account)}` : ""}`);
export const recordRevenue = (r) => call("POST", "/api/metrics/revenue", r);
export const recordFollowers = (r) => call("POST", "/api/metrics/followers", r);
export const setScheduler = (s) => call("POST", "/api/scheduler", s);
export const runCheckNow = () => call("POST", "/api/scheduler/run");
export const runNewsFlash = () => call("POST", "/api/news/flash");
export const getRoutines = () => call("GET", "/api/routines");
export const runRoutine = (id) => call("POST", `/api/routines/${encodeURIComponent(id)}/run`);
export const readNotifications = (ids) => call("POST", "/api/notifications/read", { ids });
export const decideRule = (id, approve) => call("POST", `/api/rules/${encodeURIComponent(id)}/decision`, { approve });

/** 返事を少しずつ受け取る。onEvent({t:"text",v}) / ({t:"actions",v}) / ({t:"done",reply,mood,actions}) */
export async function chatStream(message, history, onEvent) {
  const r = await fetch("/api/chat/stream", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ message, history }),
  });
  if (!r.ok || !r.body) throw new Error(`通信エラー(${r.status})`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "", done = null;
  for (;;) {
    const { value, done: end } = await reader.read();
    if (end) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line) continue;
      const ev = JSON.parse(line);
      if (ev.t === "done") done = ev;
      onEvent(ev);
    }
  }
  if (!done) throw new Error("返事が途中で切れました");
  return done;
}

export const getToPost = () => call("GET", "/api/content/to_post");
export const getAllPosts = () => call("GET", "/api/content/posts");
export const schedulePost = (path, date) => call("POST", "/api/content/schedule", { path, date });
export const getOrg = () => call("GET", "/api/org");
export const getManual = (name) => call("GET", `/api/org/manual/${encodeURIComponent(name)}`);
export const search = (q) => call("GET", `/api/search?q=${encodeURIComponent(q)}`);
export const getDiagnostics = () => call("GET", "/api/diagnostics");
export const getAccounts = (account = "main") => call("GET", `/api/accounts?account=${encodeURIComponent(account)}`);
export const getAccount = (p, account = "main") => call("GET", `/api/accounts/${encodeURIComponent(p)}?account=${encodeURIComponent(account)}`);
export const addInsight = (p, values, date, perPost = false, account = "main") => call("POST", `/api/accounts/${encodeURIComponent(p)}/insights`, { values, date, per_post: perPost, account });
export const getPostResults = (p, id, account = "main") => call("GET", `/api/accounts/${encodeURIComponent(p)}/results?id=${encodeURIComponent(id)}&account=${encodeURIComponent(account)}`);
export const markCrossposted = (p, path, undo = false) => call("POST", `/api/accounts/${encodeURIComponent(p)}/crossposted`, { path, undo });
export const addImprovement = (p, text, account = "main") => call("POST", `/api/accounts/${encodeURIComponent(p)}/improvements`, { text, account });
// 請け負いの提案(ランサーズ・ココナラ。2026-11-12)
export const registerAccount = (platform, url, account = "main") => call("POST", "/api/accounts", { platform, url, account });
export const addAccountSet = (label, note = "") => call("POST", "/api/account_sets", { label, note });
export const getStamps = (kind = "") => call("GET", `/api/stamps${kind ? `?kind=${kind}` : ""}`);
export const decideStamp = (id, action, comment = "", url = "") => call("POST", `/api/stamps/${encodeURIComponent(id)}/decision`, { action, comment, url });
export const syncStats = (only = "") => call("POST", `/api/stats/sync${only ? `?only=${encodeURIComponent(only)}` : ""}`);
export const getProposals = (service) => call("GET", `/api/proposals${service ? `?service=${encodeURIComponent(service)}` : ""}`);
export const addProposal = (p) => call("POST", "/api/proposals", p);
export const patchProposal = (id, p) => call("PATCH", `/api/proposals/${encodeURIComponent(id)}`, p);
export const proposalRevenue = (id, amount, date) => call("POST", `/api/proposals/${encodeURIComponent(id)}/revenue`, { amount, date });
export const startAnalysisExport = (account, start, end) => call("POST", "/api/analysis/export", { account, start, end });
export const getAnalysisExport = (id) => call("GET", `/api/analysis/export/${encodeURIComponent(id)}`);
export const getAnalysisMuse = (id) => call("GET", `/api/analysis/export/${encodeURIComponent(id)}/muse`);
export const getGoals = (month = "", week = "", account = "main") => call("GET", `/api/goals?month=${encodeURIComponent(month)}&week=${encodeURIComponent(week)}&account=${encodeURIComponent(account)}`);
export const getKnowledge = () => call("GET", "/api/knowledge");
export const searchKnowledge = (q) => call("GET", `/api/knowledge/search?q=${encodeURIComponent(q)}`);
export const addPref = (p) => call("POST", "/api/knowledge/prefs", p);
export const decidePref = (id, approve, revised = "") => call("POST", `/api/knowledge/prefs/${encodeURIComponent(id)}`, { approve, revised });
export const getMeetings = () => call("GET", "/api/meetings");
export const startMeeting = (kind, topic = "", departments = null) => call("POST", "/api/meetings", { kind, topic, departments });

// 参考動画の分析(動画は本文そのままで送る)
export const listVideoRefs = () => call("GET", "/api/video_refs");
export function uploadVideoRef(file, name, note, onProgress) {
  // 送る進み具合を出したいので fetch ではなく XMLHttpRequest を使う
  return new Promise((resolve, reject) => {
    const q = new URLSearchParams({ name: name || "", note: note || "" });
    const x = new XMLHttpRequest();
    x.open("POST", `/api/video_refs?${q}`);
    x.setRequestHeader("x-filename", encodeURIComponent(file.name));
    x.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(Math.round((e.loaded / e.total) * 100)); };
    x.onload = () => {
      let data = {};
      try { data = JSON.parse(x.responseText || "{}"); } catch { /* 中身なし */ }
      x.status >= 200 && x.status < 300 ? resolve(data) : reject(new Error(data.error || `通信エラー(${x.status})`));
    };
    x.onerror = () => reject(new Error("秘書ハブにつながりませんでした"));
    x.send(file);
  });
}

// Muse の答え(社長が Instagram の Muse に聞いた答えを貼る)
export const getMuse = () => call("GET", "/api/muse");
export const saveMuse = (text, kind, question = "") => call("POST", "/api/muse", { text, kind, question });
export const connectToken = (platform, account, token) => call("POST", "/api/connect_token", { platform, account, token });
export const resumeVideoRef = (folder) => call("POST", "/api/video_refs/resume", { folder });
export const getMagazines = (account = "") => call("GET", `/api/magazines?account=${encodeURIComponent(account)}`);
export const markMagazineCreated = (id, created = true) => call("POST", `/api/magazines/${encodeURIComponent(id)}/created`, { created });
// 秘書ハブの外で作った投稿(Muse など)を URL で足す(2026-11-20)
export const getExternalPosts = (account = "main", platform = "") => call("GET", `/api/external_posts?account=${encodeURIComponent(account)}&platform=${encodeURIComponent(platform)}`);
export const previewExternalPost = (url, account = "main") => call("POST", "/api/external_posts/preview", { url, account });
export const addExternalPost = (url, account = "main", note = "", allowOther = false) => call("POST", "/api/external_posts", { url, account, note, allow_other: allowOther });
export const patchExternalPost = (platform, id, values, account = "main") => call("PATCH", `/api/external_posts/${encodeURIComponent(platform)}/${encodeURIComponent(id)}`, { ...values, account });
export const removeExternalPost = (platform, id, account = "main") => call("DELETE", `/api/external_posts/${encodeURIComponent(platform)}/${encodeURIComponent(id)}?account=${encodeURIComponent(account)}`);
export const refreshExternalPosts = (account = "main") => call("POST", `/api/external_posts/refresh?account=${encodeURIComponent(account)}`);
