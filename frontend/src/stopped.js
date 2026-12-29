// 「止まった作業」に出すかどうか(2026-12-29 社長「止まった作業ってのが何件かあるんやけどなんで?」)
// 次の2つは、もう止まっていないので出さない:
// ・秘書ハブの再起動で中断しただけの作業(秘書ハブが引き継ぎメモの続きから自動で頼み直す。失敗ではない)
// ・同じタスクの作業が、そのあと頼み直されて動いている・終わったもの
export function stillStopped(j, jobs) {
  if (j.status !== "error") return false;
  if (/再起動で中断/.test(j.output || "")) return false;
  const at = j.started || "";
  if (j.task_key && (jobs || []).some((k) => k.id !== j.id && k.task_key === j.task_key && (k.started || "") > at && k.status !== "error")) return false;
  return true;
}
