#!/usr/bin/env node
// 秘書ハブの画面を撮る道具(2026-12-08 社長 A「部署の作業から秘書ハブの画面が撮れないのは問題」)。
// 部署は会社のフォルダ(ai-company)で動かす。撮れるのは秘書ハブの決めた画面だけで、外のサイトは開かない・
// 書き換える操作(GET 以外の API)は止める。撮影用の表示(?shot=1)で、メール・リンク・金額・ID を伏せる。
//
// 使い方:
//   静止画: node <秘書ハブ>/tools/hub_shot/hub_shot.mjs --tab jobs --out content/output/2026-50/_work/110_hub_jobs
//   録画:   node <秘書ハブ>/tools/hub_shot/hub_shot.mjs --tab jobs --video 8 --scroll 120 --out content/output/2026-50/_work/110_hub_jobs
// 決まり:
//   --tab     jobs(部署の作業・進み具合)/ tasks(タスク)/ org(組織図)/ calendar(予定) のどれか
//   --out     content/output/ の下だけ(拡張子は付けない。静止画は .png、録画は .mp4 になる)
//   --size    1080x1920(縦。既定)か 1920x1080(横)など。--scale は細かさ(既定 2)
//   --video   録画の秒数(付けなければ静止画)。--fps(既定 30)。--scroll は1秒に何 px 下へ流すか(既定 0)
//   --click   撮る前に押す文字(例: --click "T-955")。何回でも書ける。押しても書き換える操作は止まる
//   --wait    開いてから撮るまでの秒(既定 3)
// 撮った物は投稿に使う前に、品質管理部が「伏せるべき物が映っていないか」を1コマずつ見る(playbooks/hub_shot.md)
import { createRequire } from "module";
import { existsSync, mkdirSync, writeFileSync, rmSync } from "fs";
import { resolve, dirname, join, relative, isAbsolute } from "path";
import { spawnSync } from "child_process";
import { fileURLToPath } from "url";
import { tmpdir } from "os";
import { mkdtempSync } from "fs";

const HERE = dirname(fileURLToPath(import.meta.url));
const require = createRequire(join(HERE, "..", "reel", "package.json"));
const { chromium } = require("playwright-core");

const TABS = ["jobs", "tasks", "org", "calendar"];
const HUB = (process.env.HUB_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const FONT_HOSTS = ["fonts.googleapis.com", "fonts.gstatic.com"];

function args() {
  const a = process.argv.slice(2), o = { click: [] };
  for (let i = 0; i < a.length; i++) {
    const k = a[i].replace(/^--/, ""), v = a[i + 1];
    if (k === "click") { o.click.push(v); i++; } else { o[k] = v; i++; }
  }
  return o;
}
const o = args();
const fail = (m) => { console.error("止めました: " + m); process.exit(1); };
if (!TABS.includes(o.tab)) fail(`--tab は ${TABS.join(" / ")} のどれか`);
if (!o.out) fail("--out が無い(例: content/output/2026-50/_work/110_hub_jobs)");
const out = resolve(o.out);
const rel = relative(resolve("content/output"), out);
if (rel.startsWith("..") || isAbsolute(rel)) fail("--out は会社のフォルダの content/output/ の下だけ");
const [W, H] = (o.size || "1080x1920").split("x").map(Number);
if (!W || !H || W > 4000 || H > 4000) fail("--size は 1080x1920 のように書く");
const SCALE = Math.min(Number(o.scale || 2), 3);
const VIDEO = Math.min(Number(o.video || 0), 60);
const FPS = Math.min(Number(o.fps || 30), 60);
const SCROLL = Number(o.scroll || 0);
const WAIT = Math.min(Number(o.wait || 3), 20);
mkdirSync(dirname(out), { recursive: true });

const chromePaths = [process.env.CHROME_PATH, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium", "/opt/pw-browsers/chromium", "/usr/bin/chromium", "/usr/bin/google-chrome"].filter(Boolean);
const executablePath = chromePaths.find((p) => existsSync(p));
const browser = await chromium.launch({ ...(executablePath ? { executablePath } : { channel: "chrome" }) });
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: SCALE, locale: "ja-JP" });
let blocked = 0;
await ctx.route("**/*", (route) => {
  const req = route.request(), u = new URL(req.url());
  const hub = req.url().startsWith(HUB) || ["127.0.0.1", "localhost"].includes(u.hostname);
  if (!hub && !FONT_HOSTS.includes(u.hostname)) { blocked++; return route.abort(); }  // 外のサイトは開かない
  if (hub && req.method() !== "GET" && u.pathname.startsWith("/api/")) { blocked++; return route.abort(); }  // 書き換える操作は止める
  return route.continue();
});
const page = await ctx.newPage();
page.on("pageerror", (e) => console.error("画面のエラー:", e.message));
try {
  await page.goto(`${HUB}/?shot=1&tab=${o.tab}`, { waitUntil: "networkidle", timeout: 30000 });
} catch (e) {
  await browser.close();
  fail(`秘書ハブ(${HUB})が開けない: ${e.message.split("\n")[0]}`);
}
await page.evaluate(() => document.fonts.ready);
await page.waitForTimeout(WAIT * 1000);
for (const t of o.click) {
  const el = page.getByText(t, { exact: false }).first();
  if (!(await el.count())) { console.error(`押す文字が見つからない(飛ばした): ${t}`); continue; }
  await el.click().catch((e) => console.error(`押せなかった: ${t}: ${e.message.split("\n")[0]}`));
  await page.waitForTimeout(1200);
}
const masked = await page.evaluate(() => document.documentElement.dataset.shot === "1");
if (!masked) { await browser.close(); fail("撮影用の表示(伏せる仕組み)が効いていない。秘書ハブを再起動してから撮る"); }

// 一番大きく流れる場所(部署の作業の欄など)を探して、そこを流す
async function scrollBy(px) {
  await page.evaluate((px) => {
    const els = [...document.querySelectorAll("*")].filter((e) => e.scrollHeight > e.clientHeight + 20 &&
      ["auto", "scroll"].includes(getComputedStyle(e).overflowY));
    const el = els.sort((a, b) => b.clientHeight * b.clientWidth - a.clientHeight * a.clientWidth)[0] || document.scrollingElement;
    el.scrollTop += px;
  }, px);
}

if (!VIDEO) {
  await page.screenshot({ path: out + ".png" });
  console.log(`撮りました: ${relative(process.cwd(), out)}.png(${W * SCALE}×${H * SCALE}・止めた外部/書き換え ${blocked}件)`);
} else {
  const work = mkdtempSync(join(tmpdir(), "hub-shot-"));
  const shots = [], t0 = Date.now();
  let i = 0, lastT = t0;
  while (Date.now() - t0 < VIDEO * 1000) {
    const f = join(work, `f${String(i++).padStart(5, "0")}.png`);
    await page.screenshot({ path: f });
    const now = Date.now();
    shots.push({ f, t: now });
    if (SCROLL) await scrollBy(SCROLL * (now - lastT) / 1000);
    lastT = now;
    const next = t0 + i * (1000 / FPS);
    if (next > Date.now()) await page.waitForTimeout(next - Date.now());
  }
  // コマごとの実際の長さで並べ、一定のコマ数の mp4 にする
  const list = shots.map((s, k) => `file '${s.f}'\nduration ${(((shots[k + 1]?.t ?? t0 + VIDEO * 1000) - s.t) / 1000).toFixed(4)}`).join("\n")
    + `\nfile '${shots[shots.length - 1].f}'\n`;
  writeFileSync(join(work, "list.txt"), list);
  const ff = process.env.FFMPEG || "ffmpeg";
  const r = spawnSync(ff, ["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", join(work, "list.txt"),
    "-vf", `fps=${FPS},scale=trunc(iw/2)*2:trunc(ih/2)*2`, "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p", out + ".mp4"], { stdio: "inherit" });
  rmSync(work, { recursive: true, force: true });
  if (r.status !== 0) { await browser.close(); fail("mp4 にできなかった(ffmpeg)"); }
  console.log(`録りました: ${relative(process.cwd(), out)}.mp4(${VIDEO}秒・撮れたコマ ${shots.length}・止めた外部/書き換え ${blocked}件)`);
}
await browser.close();
