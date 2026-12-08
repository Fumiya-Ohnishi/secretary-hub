import React, { useEffect, useRef } from "react";

/**
 * 動画のセナ(2026-12-07 社長「こんな感じの綺麗な感じがいい」→ A)。
 * AI で作った短い動画(public/sena_video/)を、話す・待つ・身振りで切り替えて流す。声は秘書ハブの読み上げのまま(動画は無音)。
 * 切り替えは 2 枚の <video> を重ねて 0.3 秒で入れ替える(つなぎ目を目立たせない)。
 */
const BASE = import.meta.env.BASE_URL;
const src = (n) => `${BASE}sena_video/${n}.mp4`;
const LOOPS = new Set(["idle", "talk", "think", "nod"]); // くり返す動画。think・nod は考え中・聞いている間だけ流し、状態が変わればすぐ切り替える(2026-12-08 社長が Gemini で作った)
// どの動画があるかは sena_video/manifest.json に書く(無い動画は使わない。greet・think・nod は 2026-12-08 に Gemini 版を足した)
// 話している途中に入れる身振りは、最後まで口が動き続ける動画だけ(manifest の speakGestures)。
// point・open は途中から口を閉じるので、話している間には入れない(2026-12-07 社長「まだ話してるのに口が閉じてる」→ A)
let HAVE = new Set(["idle", "talk"]);
let GESTURES = [];
const ready = fetch(`${BASE}sena_video/manifest.json`, { cache: "no-cache" }).then((r) => r.json())
  .then((m) => { HAVE = new Set(m.clips || []); GESTURES = (m.speakGestures || []).filter((g) => HAVE.has(g)); }).catch(() => {});

export default function VideoSena({ mood, speaking, state }) {
  const aRef = useRef(null), bRef = useRef(null);
  const cur = useRef({ el: 0, name: "", oneShot: false });
  const want = useRef({ speaking, state });
  const nextGesture = useRef(0);
  want.current = { speaking, state };

  const play = (name) => {
    if (!HAVE.has(name)) name = want.current.speaking && HAVE.has("talk") ? "talk" : "idle";
    if (name === cur.current.name && LOOPS.has(name)) return;
    const els = [aRef.current, bRef.current];
    if (!els[0] || !els[1]) return;
    const nxt = els[1 - cur.current.el], old = els[cur.current.el];
    nxt.loop = LOOPS.has(name);
    if (!nxt.src.endsWith(`/${name}.mp4`)) nxt.src = src(name);
    nxt.currentTime = 0;
    nxt.play().catch(() => {});
    nxt.style.opacity = "1"; old.style.opacity = "0";
    setTimeout(() => { if (old.style.opacity === "0") old.pause(); }, 350);
    cur.current = { el: 1 - cur.current.el, name, oneShot: !LOOPS.has(name) };
  };

  useEffect(() => {
    ready.then(() => play("greet")); // 画面を開いたら会釈から
    const tick = setInterval(() => {
      const now = performance.now();
      const { speaking: sp } = want.current;
      const c = cur.current;
      const el = [aRef.current, bRef.current][c.el];
      if (c.oneShot && el && !el.ended && (!(el.duration > 0) || el.currentTime < el.duration - 0.35)) return; // 身振りの途中は待つ
      const st = want.current.state;
      if (!sp && st === "thinking" && HAVE.has("think")) { if (c.name !== "think") play("think"); return; }
      if (!sp && st === "listening" && HAVE.has("nod")) { if (c.name !== "nod") play("nod"); return; }
      if (sp) {
        if (!nextGesture.current) nextGesture.current = now + 1500 + Math.random() * 1500;
        if (GESTURES.length && now > nextGesture.current) {
          nextGesture.current = now + 4500 + Math.random() * 3500;
          return play(GESTURES[Math.floor(Math.random() * GESTURES.length)]);
        }
        if (c.name !== "talk") play("talk");
      } else {
        nextGesture.current = 0;
        if (c.name !== "idle") play("idle");
      }
    }, 120);
    return () => clearInterval(tick);
  }, []);

  // 喜んだ瞬間は両手を広げる(話している間は口が合わないので入れない)
  useEffect(() => { if (mood === "pleased" && !want.current.speaking && GESTURES.includes("open")) play("open"); }, [mood]);

  const style = { position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "cover", objectPosition: "center 18%",
                  transition: "opacity .3s ease", opacity: 0 };
  return (
    <div className="video-sena" style={{ position: "absolute", inset: 0 }} aria-label="セナ">
      <video ref={aRef} muted playsInline preload="auto" poster={`${BASE}sena_video/poster.jpg`} style={{ ...style, opacity: 1 }} />
      <video ref={bRef} muted playsInline preload="auto" style={style} />
    </div>
  );
}
