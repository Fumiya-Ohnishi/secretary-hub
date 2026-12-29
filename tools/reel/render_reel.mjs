// リールの自動制作: 台本(JSON)→ VOICEVOX の声 → Live2D の秘書を1コマずつ録画 → テロップ・BGM つきの縦動画(MP4)
//
// 使い方(秘書ハブと VOICEVOX を起動した状態で):
//   node tools/reel/render_reel.mjs <台本.json> <出力.mp4>
//   例: node ~/secretary-hub/tools/reel/render_reel.mjs ~/ai-company/content/drafts/2026-46/02_ig_reel.reel.json ~/ai-company/content/output/2026-46/02_reel.mp4
//
// 必要なもの: Google Chrome、ffmpeg(brew install ffmpeg)、このフォルダで一度だけ `npm install`
// 台本の形式は ai-company/playbooks/reel_format.md
import { chromium } from "playwright-core";
import { makeWork } from "./tmpwork.mjs";
import { readFileSync, writeFileSync, mkdirSync, existsSync, mkdtempSync } from "fs";
import { resolve, dirname, join, isAbsolute } from "path";
import { tmpdir } from "os";
import { spawnSync } from "child_process";

const HUB = process.env.HUB_URL || "http://localhost:8000";
// 話す速さは 1.1 まで(2026-12-29 社長 A「動画のペースが早くて字を読んでいる間に次へ進む」→ 1.2→1.1。台本に 1.2 と書いてあっても 1.1 にする)。
// 声の高さ(キー)は変えない(2026-12-07 社長 P-119)
const MAX_SPEED = 1.1;
const reelSpeed = (s) => Math.min(Number(s ?? MAX_SPEED) || MAX_SPEED, MAX_SPEED);
// 表情(mood)から声の調子(tone)を決める。台本の lines[].tone があればそちらを優先(2026-11-15 社長「もっと抑揚を」)
const MOOD_TONE = { normal: "", pleased: "joy", thinking: "soft", pouty: "serious", surprised: "excited" };
const FPS = Number(process.env.REEL_FPS || 30);
const INTRO = 0.1, GAP = 0.25, OUTRO = 1.0; // 秒(2026-11-11: 冒頭の無音 0.6→0.1。0秒目から声)

const [specPath, outPath] = process.argv.slice(2);
if (!specPath || !outPath) {
  console.error("使い方: node tools/reel/render_reel.mjs <台本.json> <出力.mp4>");
  process.exit(1);
}
const spec = JSON.parse(readFileSync(specPath, "utf-8"));

// 動画の声はありす音声室の登録済みキャラクター(2026-12-25 社長)。台本の character(セナ・ありす・おばけ・もか)。
// 書いていなければ、前の VOICEVOX の話者から当てる(102 ユーレイちゃん=段取りおばけ → おばけ、それ以外 → セナ)。
// "voice_engine": "VOICEVOX" と書いた台本だけ前のとおり VOICEVOX で作る
const VOICE_CHARACTER = spec.voice_engine === "VOICEVOX" ? null : (spec.character ?? (spec.speaker === 102 ? "おばけ" : "セナ"));
if (VOICE_CHARACTER && (!spec.credit || /^VOICEVOX/.test(spec.credit))) spec.credit = "声: AIの合成音声(Qwen3-TTS)";
if (!Array.isArray(spec.lines) || !spec.lines.length) throw new Error("台本に lines がありません");
const ffmpeg = process.env.FFMPEG || "ffmpeg";
if (spawnSync(ffmpeg, ["-version"]).status !== 0) throw new Error("ffmpeg が見つかりません。ターミナルで `brew install ffmpeg` を実行してください");

// ---- 1. 声(秘書ハブ経由で ありす音声室。voice_engine が VOICEVOX の台本だけ VOICEVOX)----
function parseWav(buf) {
  let off = 12, fmt = null, data = null;
  while (off + 8 <= buf.length) {
    const id = buf.toString("ascii", off, off + 4), size = buf.readUInt32LE(off + 4);
    if (id === "fmt ") fmt = { channels: buf.readUInt16LE(off + 10), rate: buf.readUInt32LE(off + 12), bits: buf.readUInt16LE(off + 22) };
    if (id === "data") data = buf.subarray(off + 8, off + 8 + size);
    off += 8 + size + (size % 2);
  }
  if (!fmt || !data || fmt.bits !== 16) throw new Error("音声の形式が想定外です(16bit WAV を想定)");
  const n = data.length / 2 / fmt.channels, mono = new Float32Array(n);
  for (let i = 0; i < n; i++) mono[i] = data.readInt16LE(i * 2 * fmt.channels) / 32768;
  return { rate: fmt.rate, samples: mono };
}

console.log(`台本: ${spec.lines.length}行 / テーマ ${spec.theme || "B"}`);
const voices = [];
for (const [i, line] of spec.lines.entries()) {
  const r = await fetch(`${HUB}/api/tts`, { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ text: line.speech ?? line.text, character: VOICE_CHARACTER, speaker: VOICE_CHARACTER ? null : (spec.speaker ?? null), tone: line.tone ?? MOOD_TONE[line.mood] ?? "", speed: reelSpeed(spec.speed) }) });
  if (!r.ok) throw new Error(`声を作れませんでした(${i + 1}行目): ${await r.text()}  ※ありす音声室(または VOICEVOX)と秘書ハブが起動しているか確認`);
  voices.push(parseWav(Buffer.from(await r.arrayBuffer())));
  process.stdout.write(`  声 ${i + 1}/${spec.lines.length}\r`);
}
const rate = voices[0].rate;
if (voices.some((v) => v.rate !== rate)) throw new Error("声のサンプリングレートがそろっていません");

// ---- 2. 時間割と、1コマごとの声の大きさ(口パク用)----
const lines = [];
let t = INTRO;
// 字を読む時間(2026-12-29 社長 A): 声が終わっても「字数÷6字/秒+1秒」より早く次の行へ進めない
const readSec = (line) => [...String(line.caption ?? line.text ?? "").replace(/\*\*|\s/g, "")].length / 6 + 1.0;
voices.forEach((v, index) => {
  const dur = v.samples.length / rate;
  const hold = Math.max(dur, readSec(spec.lines[index]), Number(spec.lines[index].hold) || 0);
  lines.push({ index, start: t, end: t + dur, hold_to: t + hold });
  t += hold + GAP;
});
const duration = t - GAP + OUTRO;
const total = Math.ceil(duration * rate), pcm = new Float32Array(total);
lines.forEach((l, k) => pcm.set(voices[k].samples, Math.round(l.start * rate)));
const frames = Math.ceil(duration * FPS), per = rate / FPS, levels = [];
for (let f = 0; f < frames; f++) {
  let s = 0, n = 0;
  for (let i = Math.floor(f * per); i < Math.min(total, Math.floor((f + 1) * per)); i++) { s += pcm[i] * pcm[i]; n++; }
  levels.push(n ? Math.sqrt(s / n) : 0);
}
if (duration > 60) console.warn(`⚠ ${duration.toFixed(1)}秒あります(リールは30〜45秒が目安)`);

const work = makeWork("reel-"); // 終わったら自動で消す(tmpwork.mjs)
const wav = Buffer.alloc(44 + total * 2);
wav.write("RIFF", 0); wav.writeUInt32LE(36 + total * 2, 4); wav.write("WAVE", 8); wav.write("fmt ", 12);
wav.writeUInt32LE(16, 16); wav.writeUInt16LE(1, 20); wav.writeUInt16LE(1, 22); wav.writeUInt32LE(rate, 24);
wav.writeUInt32LE(rate * 2, 28); wav.writeUInt16LE(2, 32); wav.writeUInt16LE(16, 34); wav.write("data", 36); wav.writeUInt32LE(total * 2, 40);
for (let i = 0; i < total; i++) wav.writeInt16LE(Math.max(-32768, Math.min(32767, Math.round(pcm[i] * 32767))), 44 + i * 2);
writeFileSync(join(work, "voice.wav"), wav);

// ---- 3. Live2D の秘書を1コマずつ描いて保存 ----
const chromePaths = [process.env.CHROME_PATH, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium", "/opt/pw-browsers/chromium", "/usr/bin/chromium", "/usr/bin/google-chrome"].filter(Boolean);
const executablePath = chromePaths.find((p) => existsSync(p));
const browser = await chromium.launch({ ...(executablePath ? { executablePath } : { channel: "chrome" }),
  args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--autoplay-policy=no-user-gesture-required"] });
const page = await browser.newPage({ viewport: { width: 1080, height: 1920 }, deviceScaleFactor: 1 });
page.on("pageerror", (e) => console.error("画面のエラー:", e.message));
await page.goto(`${HUB}/reel.html`);
const ok = await page.evaluate(() => window.reelReady());
if (ok !== true) throw new Error(`リール制作スタジオを開けませんでした: ${ok}(Cubism Core の配置を確認)`);
await page.evaluate(([s, tl]) => window.reelSetup(s, tl), [spec, { fps: FPS, duration, gap: GAP, lines, levels }]);
mkdirSync(join(work, "frames"), { recursive: true });
const started = Date.now();
for (let f = 0; f < frames; f++) {
  await page.evaluate((i) => window.reelFrame(i), f);
  await page.screenshot({ path: join(work, "frames", `${String(f).padStart(5, "0")}.jpg`), type: "jpeg", quality: 88 });
  if (f % 30 === 0) process.stdout.write(`  録画 ${f}/${frames}コマ(${Math.round((Date.now() - started) / 1000)}秒)\r`);
}
await browser.close();

// ---- 4. 動画にまとめる(BGM があれば小さく重ねる)----
mkdirSync(dirname(resolve(outPath)), { recursive: true });
const args = ["-y", "-loglevel", "error", "-framerate", String(FPS), "-i", join(work, "frames", "%05d.jpg"), "-i", join(work, "voice.wav")];
// bgm: "auto" なら OpenTracks の3曲を順に回す(2026-11-20 P-088)。音量の決まりは 0.07
if (spec.bgm === "auto") {
  const { nextBgm } = await import("./next_bgm.mjs");
  const nb = nextBgm(process.env.AI_COMPANY_DIR || resolve(dirname(new URL(import.meta.url).pathname), "../../../ai-company"));
  spec.bgm = nb.bgm;
  spec.bgm_volume = spec.bgm_volume ?? nb.bgm_volume;
  console.log(`BGM: ${nb.title}(${nb.credit})`);
}
if (spec.bgm) {
  const companyDir = process.env.AI_COMPANY_DIR || resolve(dirname(new URL(import.meta.url).pathname), "../../../ai-company");
  const bgm = isAbsolute(spec.bgm) ? spec.bgm : resolve(companyDir, spec.bgm);
  if (!existsSync(bgm)) throw new Error(`BGM が見つかりません: ${bgm}`);
  args.push("-stream_loop", "-1", "-i", bgm, "-filter_complex",
    `[2:a]volume=${spec.bgm_volume ?? 0.07}[b];[1:a][b]amix=inputs=2:duration=first:dropout_transition=0[a]`, "-map", "0:v", "-map", "[a]");
}
args.push("-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "20", "-r", String(FPS), "-c:a", "aac", "-b:a", "160k", "-shortest", resolve(outPath));
const enc = spawnSync(ffmpeg, args, { stdio: "inherit" });
if (enc.status !== 0) throw new Error("ffmpeg で動画にできませんでした");
// 表紙用の1枚(タイトルが見えている最初のコマ)
spawnSync(ffmpeg, ["-y", "-loglevel", "error", "-i", join(work, "frames", "00005.jpg"), resolve(outPath).replace(/\.mp4$/, "_cover.jpg")]);
console.log(`\n完成: ${resolve(outPath)}(${duration.toFixed(1)}秒・${frames}コマ)`);
