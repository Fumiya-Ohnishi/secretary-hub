#!/usr/bin/env python3
"""Edits の順番札(2026-12-08 社長「12/9 7:00 までに全部」)。
部署の作業が Edits の道具(mcp__edits__*)を使う直前に Claude Code のフックから呼ばれ、
ほかの作業が Edits を使っている間は待つ。札は作業が終わると秘書ハブが外す。
台本・場面・書き出しは待たずに同時に進められ、Edits を触る所だけが1つずつになる。"""
import os
import sys
import time
from pathlib import Path

LOCK = Path(os.environ.get("HUB_EDITS_LOCK", ""))
ME = os.environ.get("HUB_JOB_ID", "")
# 札を持った作業が Edits をこの秒数使っていなければ、待っている作業が札を引き継ぐ(2026-12-09 社長「セナ側で独占されては困る」。
# 札は作業の最後まで持たれ、組み立て・書き出し(数分)のあとの点検や記録の間も、ほかの作業が Edits を使えなかった)
IDLE_SEC = 10 * 60


def main():
    if not LOCK.name or not ME:
        return 0
    wait = LOCK.parent / f"edits_wait_{ME}"  # 秘書ハブの画面に「Edits の順番待ち」の札を出すための印
    try:
        return _loop(wait)
    finally:
        try:
            wait.unlink()
        except FileNotFoundError:
            pass


def _loop(wait):
    while True:
        try:
            fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, ME.encode())
            os.close(fd)
            return 0
        except FileExistsError:
            try:
                if LOCK.read_text().strip() == ME:
                    os.utime(LOCK)  # 使った時刻を札に残す(引き継ぎの目安)
                    return 0
                if time.time() - LOCK.stat().st_mtime > IDLE_SEC:  # 持ち主が Edits をしばらく使っていない → 引き継ぐ
                    LOCK.write_text(ME)
                    return 0
            except FileNotFoundError:
                continue
        wait.touch()
        time.sleep(10)


if __name__ == "__main__":
    sys.exit(main())
