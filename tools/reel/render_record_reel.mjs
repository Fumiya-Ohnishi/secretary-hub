// 実録リールの書き出し: 場面の HTML(紙・カード・1本の線)+ 右下に小さく Live2D の秘書 + VOICEVOX の声 → 縦動画(MP4)
//
// 使い方(秘書ハブを起動した状態で。VOICEVOX も起動していれば声が入る):
//   node tools/reel/render_record_reel.mjs <台本.json> <出力.mp4>
//   例: node ~/secretary-hub/tools/reel/render_record_reel.mjs ~/ai-company/content/drafts/2026-46/r1.reel.json ~/ai-company/content/output/2026-46/r1.mp4
//
// 台本(JSON):
//   scene  … 場面の HTML(台本からの相対パス)。window.sceneSetup(spec, timeline) と window.sceneFrame(t) を持つ
//   lines  … [{ text, caption?, speech?, mood?, sec? }]。声があれば声の長さ、なければ sec(または文字数)で時間を決める
//   avatar … { x, y, w }  秘書を置く位置と幅(px)。省略すると秘書なし
//   credit … 声を使うときは必須「VOICEVOX:冥鳴ひまり」(場面側で表示する)
//   silent_ok … true なら VOICEVOX が無くても声なしで書き出す(テロップだけで成立する台本に限る)
//
// Edits で仕上げる用(2026-12-07 社長「テロップも Edits で。カット割りして渡した方が編集の道具をたくさん使える」):
//   node tools/reel/render_record_reel.mjs <台本.json> <出力フォルダ> --cuts
//   → テロップを消した絵(場面の #tele・.tele・[data-telop] を隠す)で、台本の1行=1カットの mp4(声つき)を cut_01.mp4… に、
//     声だけの voice.wav、カットごとのテロップ・強調の語(**…**)・秒を cuts.json に書き出す。テロップは Edits で入れる
//   --cuts は高画質(2026-12-08 社長「カットも高画質で」「4K にして」): 2160×3840(4K)で描き、カットはコマ画像から直接
//     1回だけ圧縮する(書き出した mp4 を切り直さない=画質を2回落とさない)。倍率は REEL_SCALE で変えられる(例: 4/3=1.3333 で 1440×2560)
import { chromium } from "playwright-core";
import { makeWork } from "./tmpwork.mjs";
import { readFileSync, writeFileSync, mkdirSync, existsSync, mkdtempSync, readdirSync, statSync, rmSync, renameSync, cpSync, utimesSync } from "fs";
import { createHash } from "crypto";
import { homedir } from "os";
import { resolve, dirname, join } from "path";
import { tmpdir } from "os";
import { pathToFileURL } from "url";
import { spawnSync } from "child_process";

const HUB = process.env.HUB_URL || "http://localhost:8000";
// 工程ごとの時間を測る(2026-12-08 社長 A「動画生成に時間がかかりすぎ」。どこが遅いかを数字で見る)
const T0 = Date.now(), TIMES = [];
let tPrev = T0;
const lap = (name, extra = {}) => { const now = Date.now(); TIMES.push({ step: name, sec: +((now - tPrev) / 1000).toFixed(1), ...extra }); tPrev = now; };
// 話す速さは 1.1 まで(2026-12-29 社長 A「動画のペースが早くて字を読んでいる間に次へ進む」→ 1.2→1.1。台本に 1.2 と書いてあっても 1.1 にする)。
// 声の高さ(キー)は変えない(2026-12-07 社長 P-119)
const MAX_SPEED = 1.1;
const reelSpeed = (s) => Math.min(Number(s ?? MAX_SPEED) || MAX_SPEED, MAX_SPEED);
// 表情(mood)から声の調子(tone)を決める。台本の lines[].tone があればそちらを優先(2026-11-15 社長「もっと抑揚を」)
const MOOD_TONE = { normal: "", pleased: "joy", thinking: "soft", pouty: "serious", surprised: "excited" };
const FPS = Number(process.env.REEL_FPS || 30);
const INTRO = 0.1, GAP = 0.3, OUTRO = 1.2; // 2026-11-11: 冒頭の無音 0.4→0.1秒(3秒以内の離脱が50%以上だったため。0秒目から声)
const CUTS = process.argv.includes("--cuts");
// 描く倍率。場面の HTML は 1080×1920 のまま、deviceScaleFactor で細かく描く(文字・線がくっきりする)
// 急ぐときは --2k(1440×2560)。台本の render_scale でも指定できる(REEL_SCALE を付けたコマンドは許可の確認で止まるため。2026-12-08 社長 A)
const ARGS = process.argv.slice(2).filter((a) => !["--cuts", "--2k"].includes(a));
const SPEC0 = ARGS[0] ? JSON.parse(readFileSync(ARGS[0], "utf-8")) : {};
const SCALE = Number(process.env.REEL_SCALE || (process.argv.includes("--2k") ? 4 / 3 : 0) || SPEC0.render_scale || (CUTS ? 2 : 1));
const OUT_W = Math.round(1080 * SCALE / 2) * 2, OUT_H = Math.round(1920 * SCALE / 2) * 2;
const HQ = CUTS || SCALE > 1;
const ENC = HQ ? ["-preset", "slow", "-crf", "14", "-tune", "animation"] : ["-preset", "medium", "-crf", "19"];
const [specPath, outArg] = ARGS;
if (!specPath || !outArg) { console.error("使い方: node tools/reel/render_record_reel.mjs <台本.json> <出力.mp4>(Edits 用は <出力フォルダ> --cuts。急ぐときは --2k)"); process.exit(1); }
const outPath = CUTS ? join(resolve(outArg), "_full_notelop.mp4") : outArg;
const spec = JSON.parse(readFileSync(specPath, "utf-8"));

// 動画の声はありす音声室の登録済みキャラクター(2026-12-25 社長)。台本の character(セナ・ありす・おばけ・もか)。
// 書いていなければ、前の VOICEVOX の話者から当てる(102 ユーレイちゃん=段取りおばけ → おばけ、それ以外 → セナ)。
// "voice_engine": "VOICEVOX" と書いた台本だけ前のとおり VOICEVOX で作る
const VOICE_CHARACTER = spec.voice_engine === "VOICEVOX" ? null : (spec.character ?? (spec.speaker === 102 ? "おばけ" : "セナ"));
if (VOICE_CHARACTER && (!spec.credit || /^VOICEVOX/.test(spec.credit))) spec.credit = "声: AIの合成音声(Qwen3-TTS)";
const sceneUrl = pathToFileURL(resolve(dirname(resolve(specPath)), spec.scene)).href;
const ffmpeg = process.env.FFMPEG || "ffmpeg";

// ---- 1. 声(秘書ハブ経由で ありす音声室。voice_engine が VOICEVOX の台本だけ VOICEVOX)。無ければ silent_ok のときだけ声なし ----
function parseWav(buf) {
  let off = 12, fmt = null, data = null;
  while (off + 8 <= buf.length) {
    const id = buf.toString("ascii", off, off + 4), size = buf.readUInt32LE(off + 4);
    if (id === "fmt ") fmt = { channels: buf.readUInt16LE(off + 10), rate: buf.readUInt32LE(off + 12), bits: buf.readUInt16LE(off + 22) };
    if (id === "data") data = buf.subarray(off + 8, off + 8 + size);
    off += 8 + size + (size % 2);
  }
  const n = data.length / 2 / fmt.channels, mono = new Float32Array(n);
  for (let i = 0; i < n; i++) mono[i] = data.readInt16LE(i * 2 * fmt.channels) / 32768;
  return { rate: fmt.rate, samples: mono };
}
let voices = null;
try {
  const vs = [];
  for (const line of spec.lines) {
    const r = await fetch(`${HUB}/api/tts`, { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ text: line.speech ?? line.text, character: VOICE_CHARACTER, speaker: VOICE_CHARACTER ? null : (spec.speaker ?? null), tone: line.tone ?? MOOD_TONE[line.mood] ?? "", speed: reelSpeed(spec.speed) }) });
    if (!r.ok || !(r.headers.get("content-type") || "").includes("audio")) throw new Error(await r.text());
    vs.push(parseWav(Buffer.from(await r.arrayBuffer())));
  }
  voices = vs;
} catch (e) {
  if (!spec.silent_ok || process.env.REEL_REQUIRE_VOICE) throw new Error(`声を作れませんでした(ありす音声室・秘書ハブを確認): ${e.message}`);
  console.warn("⚠ 声を作れないため、声なしで書き出します(silent_ok)");
}
const rate = voices ? voices[0].rate : 24000;
const lines = [];
let t = INTRO;
// 字を読む時間(2026-12-29 社長 A「動画内の文字を読んでいる間に次に進んでしまう」): 1行の画面の字は、声が終わっても
// 「字数÷6字/秒+1秒」(15字で3.5秒。hyperframes_reel.md §4 の読む時間)より早く次へ進めない。台本の hold(秒)があればそれも下限にする
const READ_CPS = 6, READ_PAD = 1.0;
const readSec = (line) => [...String(line.caption ?? line.text ?? "").replace(/\*\*|\s/g, "")].length / READ_CPS + READ_PAD;
spec.lines.forEach((line, index) => {
  const dur = voices ? voices[index].samples.length / rate : (line.sec ?? Math.max(1.6, [...(line.caption ?? line.text)].length * 0.13));
  const hold = Math.max(dur, readSec(line), Number(line.hold) || 0);
  lines.push({ index, start: t, end: t + dur, hold_to: t + hold });
  t += hold + GAP;
});
const duration = t - GAP + OUTRO;
const frames = Math.ceil(duration * FPS);
const total = Math.ceil(duration * rate), pcm = new Float32Array(total);
if (voices) lines.forEach((l, k) => pcm.set(voices[k].samples, Math.round(l.start * rate)));
const per = rate / FPS, levels = [];
for (let f = 0; f < frames; f++) {
  let s = 0, n = 0;
  for (let i = Math.floor(f * per); i < Math.min(total, Math.floor((f + 1) * per)); i++) { s += pcm[i] * pcm[i]; n++; }
  levels.push(n ? Math.sqrt(s / n) : 0);
}
const tl = { fps: FPS, duration, gap: GAP, lines, levels, voiced: !!voices };
lap("声づくり(ありす音声室)", { lines: spec.lines.length });
console.log(`台本: ${spec.lines.length}行 / ${duration.toFixed(1)}秒 / ${frames}コマ / 声: ${voices ? "あり" : "なし"}`);

const work = makeWork("rec-reel-"); // 終わったら自動で消す(tmpwork.mjs)
mkdirSync(join(work, "scene")); mkdirSync(join(work, "avatar"));
const chromePaths = [process.env.CHROME_PATH, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium", "/opt/pw-browsers/chromium", "/usr/bin/chromium", "/usr/bin/google-chrome"].filter(Boolean);
const executablePath = chromePaths.find((p) => existsSync(p));
const browser = await chromium.launch({ ...(executablePath ? { executablePath } : { channel: "chrome" }),
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--allow-file-access-from-files"] });

// ---- 2. 場面を1コマずつ ----
const scene = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: SCALE });
scene.on("pageerror", (e) => console.error("場面のエラー:", e.message));
await scene.goto(sceneUrl);
await scene.evaluate(() => document.fonts.ready);
await scene.evaluate(([s, t]) => window.sceneSetup(s, t), [spec, tl]);
if (CUTS) await scene.addStyleTag({ content: "#tele, .tele, [data-telop] { visibility: hidden !important; }" }); // テロップは Edits で入れる
for (let f = 0; f < frames; f++) {
  await scene.evaluate((x) => window.sceneFrame(x), f / FPS);
  await scene.screenshot({ path: join(work, "scene", `${String(f).padStart(5, "0")}.jpg`), type: "jpeg", quality: HQ ? 100 : 90 });
  if (f % 60 === 0) process.stdout.write(`  場面 ${f}/${frames}\r`);
}

lap("場面を1コマずつ撮る", { frames });
// ---- 3. 秘書(透明背景)を1コマずつ ----
const av = spec.avatar;
// 腕を上げる身振り(2026-12-07 腕を付けた)があれば、手が切れないように横と下を広げる。頭の大きさと位置は変えない
const ARM_GESTURES = new Set(["point", "point_left", "count", "open", "think", "wave"]);
const armClip = !!av && !av.clip && spec.lines.some((l) => ARM_GESTURES.has(l.gesture));
const avW = av ? (armClip ? Math.round(av.w * 1080 / 700) : av.w) : 0;
const avX = av ? (armClip ? Math.round(av.x - av.w * 190 / 700) : av.x) : 0;
// 秘書のコマは、声(と表情・身振り・位置)が同じなら前の書き出しと同じ絵になる。毎回5分かけて撮り直さず使い回す
// (2026-12-09 社長「動画生成に何時間もかかるのは論外」。127 はカットの書き出し10回で、毎回 秘書 約300秒を撮り直していた)
const AVATAR_CACHE = process.env.REEL_AVATAR_CACHE || join(homedir(), process.platform === "darwin" ? "Library/Caches" : ".cache", "ai-company-reel", "avatar");
const CACHE_DAYS = 7, CACHE_MAX_BYTES = 4 * 1024 ** 3;
let avatarDir = join(work, "avatar"), avatarCache = "";
function pruneAvatarCache() {
  try {
    const ents = readdirSync(AVATAR_CACHE).map((n) => {
      const d = join(AVATAR_CACHE, n);
      let bytes = 0;
      for (const f of readdirSync(d)) bytes += statSync(join(d, f)).size;
      return { d, at: statSync(d).mtimeMs, bytes };
    }).sort((a, b) => b.at - a.at);
    let sum = 0;
    for (const e of ents) {
      sum += e.bytes;
      if (Date.now() - e.at > CACHE_DAYS * 864e5 || sum > CACHE_MAX_BYTES) rmSync(e.d, { recursive: true, force: true });
    }
  } catch (e) { /* 使い回しの片づけに失敗しても書き出しは続ける */ }
}
async function avatarKey(clip) {
  // 秘書の絵を変える物だけで鍵を作る: 声の大きさの並び(口の動き)・行の時間・表情・身振り・位置・倍率・コマ数・リール制作スタジオの版
  const h = createHash("sha256");
  const html = await (await fetch(`${HUB}/reel.html`)).text();
  h.update(html);
  for (const m of html.matchAll(/<script[^>]+src="([^"]+)"/g)) h.update(await (await fetch(new URL(m[1], `${HUB}/`))).text());
  h.update(JSON.stringify({ v: 1, scale: SCALE, fps: FPS, frames, clip, armClip, avW, avX, av, mood: spec.mood ?? null,
    lines: spec.lines.map((l) => [l.mood ?? null, l.gesture ?? null]), tl }));
  return h.digest("hex").slice(0, 32);
}
const clip = !av ? null : (av.clip || (armClip ? { x: 0, y: 0, width: 1080, height: 1000 } : { x: 190, y: 0, width: 700, height: 760 })); // 頭〜胸(腕の身振りがあれば手まで)
if (av) {
  try {
    avatarCache = join(AVATAR_CACHE, await avatarKey(clip));
    if (existsSync(join(avatarCache, "ok.json")) && readdirSync(avatarCache).filter((f) => f.endsWith(".png")).length === frames) {
      avatarDir = avatarCache;
      utimesSync(avatarCache, new Date(), new Date()); // 使った物は片づけの対象から遠ざける
      console.log("  秘書のコマ: 前の書き出しと同じなので使い回します");
    }
  } catch (e) { avatarCache = ""; console.warn("⚠ 秘書のコマの使い回しを確かめられませんでした(撮り直します):", e.message); }
}
if (av && avatarDir !== avatarCache) {
  const page = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: SCALE });
  page.on("pageerror", (e) => console.error("秘書のエラー:", e.message));
  await page.goto(`${HUB}/reel.html`);
  const ok = await page.evaluate(() => window.reelReady());
  if (ok !== true) throw new Error(`リール制作スタジオを開けませんでした: ${ok}`);
  await page.evaluate(([s, t]) => window.reelSetup(s, t), [{ ...spec, avatar: true, theme: "A" }, tl]);
  for (let f = 0; f < frames; f++) {
    await page.evaluate((i) => window.reelFrame(i), f);
    await page.screenshot({ path: join(avatarDir, `${String(f).padStart(5, "0")}.png`), clip, omitBackground: true });
    if (f % 60 === 0) process.stdout.write(`  秘書 ${f}/${frames}\r`);
  }
}
await browser.close();
lap("秘書を1コマずつ撮る", { frames: av ? frames : 0, reused: !!av && avatarDir === avatarCache });
if (av && avatarCache && avatarDir !== avatarCache) {  // 撮った秘書のコマを、次の書き出しのために残す
  try {
    pruneAvatarCache();
    mkdirSync(dirname(avatarCache), { recursive: true });
    rmSync(avatarCache, { recursive: true, force: true });
    try { renameSync(avatarDir, avatarCache); } catch (e) { cpSync(avatarDir, avatarCache, { recursive: true }); }
    writeFileSync(join(avatarCache, "ok.json"), JSON.stringify({ frames, spec: specPath, at: new Date().toISOString() }));
    avatarDir = avatarCache;
  } catch (e) { console.warn("⚠ 秘書のコマを残せませんでした(書き出しは続けます):", e.message); }
}

// ---- 4. 重ねて動画に ----
const wav = Buffer.alloc(44 + total * 2);
wav.write("RIFF", 0); wav.writeUInt32LE(36 + total * 2, 4); wav.write("WAVE", 8); wav.write("fmt ", 12);
wav.writeUInt32LE(16, 16); wav.writeUInt16LE(1, 20); wav.writeUInt16LE(1, 22); wav.writeUInt32LE(rate, 24);
wav.writeUInt32LE(rate * 2, 28); wav.writeUInt16LE(2, 32); wav.writeUInt16LE(16, 34); wav.write("data", 36); wav.writeUInt32LE(total * 2, 40);
for (let i = 0; i < total; i++) wav.writeInt16LE(Math.max(-32768, Math.min(32767, Math.round(pcm[i] * 32767))), 44 + i * 2);
writeFileSync(join(work, "voice.wav"), wav);
mkdirSync(dirname(resolve(outPath)), { recursive: true });
// 場面・秘書のコマと声を重ねて圧縮する。start〜start+count のコマだけ(カット用)にもできる。座標は 1080 基準 × 倍率
const encode = (out, start = 0, count = frames) => {
  const a = ["-y", "-loglevel", "error", "-framerate", String(FPS), "-start_number", String(start), "-i", join(work, "scene", "%05d.jpg")];
  if (av) a.push("-framerate", String(FPS), "-start_number", String(start), "-i", join(avatarDir, "%05d.png"));
  a.push("-ss", (start / FPS).toFixed(4), "-t", (count / FPS).toFixed(4), "-i", join(work, "voice.wav"));
  const audioIdx = av ? 2 : 1;
  const base = `[0:v]scale=${OUT_W}:${OUT_H}:flags=lanczos,setsar=1[b]`;
  // 秘書の絵の「ほぼ透明」の所(透明度 16/255 未満)を完全に透明にしてから重ねる。撮った絵の背景にごく薄い明るい四角が残り、
  // 重ねると「セナの後ろの薄い四角」に見えていた(2026-12-09 品質管理部・127)。輪郭のなめらかさはほぼ変わらない
  const avClean = "format=rgba,lutrgb=a='if(lt(val,16),0,val)'";
  if (av) a.push("-filter_complex", `${base};[1:v]${avClean},scale=${Math.round(avW * SCALE)}:-1:flags=lanczos[a];[b][a]overlay=${Math.round(avX * SCALE)}:${Math.round(av.y * SCALE)}[v]`);
  else a.push("-filter_complex", base.replace("[b]", "[v]"));
  a.push("-map", "[v]", "-map", `${audioIdx}:a`, "-frames:v", String(count));
  a.push("-c:v", "libx264", "-pix_fmt", "yuv420p", ...ENC, "-r", String(FPS), "-c:a", "aac", "-b:a", HQ ? "256k" : "160k", "-movflags", "+faststart", out);
  return spawnSync(ffmpeg, a, { stdio: "inherit" }).status === 0;
};
if (!encode(resolve(outPath))) throw new Error("ffmpeg で動画にできませんでした");
spawnSync(ffmpeg, ["-y", "-loglevel", "error", "-i", resolve(outPath), "-ss", "0.6", "-frames:v", "1", resolve(outPath).replace(/\.mp4$/, "_cover.jpg")]);
lap("重ねて動画にする(ffmpeg)", { width: OUT_W, height: OUT_H });
console.log(`\n完成: ${resolve(outPath)}(${OUT_W}×${OUT_H}・${duration.toFixed(1)}秒・声${voices ? "あり" : "なし"})`);

// ---- 5. Edits 用: 1行=1カットに切り分ける ----
if (CUTS) {
  const dir = resolve(outArg);
  const bounds = lines.map((l, i) => (i === 0 ? 0 : l.start - GAP / 2));
  bounds.push(duration);
  const cuts = [];
  for (let i = 0; i < lines.length; i++) {
    const file = `cut_${String(i + 1).padStart(2, "0")}.mp4`;
    const f0 = Math.round(bounds[i] * FPS), f1 = i === lines.length - 1 ? frames : Math.round(bounds[i + 1] * FPS); // コマの境目にそろえる
    const a = f0 / FPS, b = f1 / FPS;
    if (!encode(join(dir, file), f0, f1 - f0)) throw new Error(`${file} を切り出せませんでした`);
    const L = spec.lines[i], cap = L.caption ?? L.text;
    cuts.push({ file, id: L.id ?? String(i + 1), start: +a.toFixed(3), end: +b.toFixed(3), sec: +(b - a).toFixed(3),
      voice_from: +(lines[i].start - a).toFixed(3), voice_to: +(lines[i].end - a).toFixed(3),
      telop: cap.replace(/\*\*/g, ""), emphasis: [...cap.matchAll(/\*\*(.+?)\*\*/g)].map((m) => m[1]), speech: L.speech ?? L.text,
      img: L.img ?? null, tone: L.tone ?? null });
  }
  writeFileSync(join(dir, "voice.wav"), wav);
  writeFileSync(join(dir, "cuts.json"), JSON.stringify({ title: spec.title ?? "", credit: spec.credit ?? "", fps: FPS, width: OUT_W, height: OUT_H, duration: +duration.toFixed(3),
    note: "テロップ・強調・切り替え・効果音・BGM は Edits で入れる(ai-company/playbooks/edits_reel.md)。voice_from/voice_to はカットの頭からの声の秒", cuts }, null, 1));
  console.log(`Edits 用: ${cuts.length}カット → ${dir}`);
}
if (CUTS) lap("カットに切り分ける(ffmpeg)");
{
  const rec = { spec: specPath, out: resolve(outPath), scale: SCALE, fps: FPS, frames, video_sec: +duration.toFixed(1),
    total_sec: +((Date.now() - T0) / 1000).toFixed(1), steps: TIMES, finished: new Date().toISOString() };
  const tp = resolve(outPath).replace(/\.mp4$/, "_timing.json");
  writeFileSync(tp, JSON.stringify(rec, null, 1));
  console.log(`かかった時間: 合計 ${rec.total_sec}秒(${TIMES.map((x) => `${x.step} ${x.sec}秒`).join("・")})→ ${tp}`);
}
