// 撮影用の表示(2026-12-08 社長 A「秘書ハブの画面が撮れないのは問題」)。
// ?shot=1&tab=jobs で開くと: 声を出さない・AI の挨拶を呼ばない・外に出してはいけない文字(メール・リンク・金額・ID)を伏せる。
// 撮るのは tools/hub_shot/hub_shot.mjs。撮った物は品質管理部が1コマずつ見てから投稿に使う。
const params = typeof location !== "undefined" ? new URLSearchParams(location.search) : new URLSearchParams();
export const SHOT = params.get("shot") === "1";
export const SHOT_TAB = params.get("tab") || "";

const RULES = [
  [/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, "●●●@●●●"],
  [/https?:\/\/[^\s)」』]+/g, "(リンク)"],
  [/[¥￥]\s*[0-9０-９][0-9０-９,，.]*/g, "¥●●"],
  [/[0-9０-９][0-9０-９,，.]*\s*(万円|円)/g, "●●$1"],
  [/\b[0-9a-f]{32}\b/gi, "●●●"],
  [/\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi, "●●●"],
  [/sk-[A-Za-z0-9_-]{8,}/g, "●●●"],
];

function maskText(s) {
  let out = s;
  for (const [re, to] of RULES) out = out.replace(re, to);
  return out;
}

function maskNode(root) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walker.nextNode())) {
    const v = n.nodeValue;
    if (!v || !v.trim()) continue;
    const m = maskText(v);
    if (m !== v) n.nodeValue = m;
  }
  root.querySelectorAll?.("input, textarea").forEach((el) => { if (el.value) el.value = maskText(el.value); });
}

export function startMasking() {
  if (!SHOT || typeof document === "undefined") return;
  document.documentElement.dataset.shot = "1";
  const run = () => maskNode(document.body);
  run();
  new MutationObserver(run).observe(document.body, { subtree: true, childList: true, characterData: true });
}
