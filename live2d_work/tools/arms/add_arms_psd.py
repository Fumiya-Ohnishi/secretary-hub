"""secretary_bust_l2d.psd に、上げた腕の差分レイヤーを足して secretary_bust_l2d_arms.psd を作る(2026-12-07)。

腕の絵は Canva の画像生成(元のセナの絵を参照にして「右手の人さし指を立てる」「両手を開く」に描き替え)で作り、
元の絵と顔で位置合わせ(align.py)してから腕だけを切り抜いた(cut_arm.py)。AI で作った絵。
  arm_r_point … 右腕を上げて人さし指を立てる(指さし・数える・考える)
  arm_r_open  … 右腕を上げて手のひらを開く(手を広げる・手を振る)
  arm_l_open  … 左腕を上げて手のひらを開く
上げた腕を見せるときは、下ろした袖(handwear-r / handwear-l)を隠す。

使い方: python live2d_work/tools/arms/add_arms_psd.py
"""
from pathlib import Path
import sys
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from prepare_l2d_psd import load, save  # noqa: E402

WORK = Path(__file__).resolve().parents[2]
SRC = WORK / "secretary_psd" / "secretary_bust_l2d.psd"
DST = WORK / "secretary_psd" / "secretary_bust_l2d_arms.psd"
ARMS = ["arm_r_point", "arm_r_open", "arm_l_open"]


def main():
    size, layers = load(SRC)
    for name in ARMS:
        rgba = np.asarray(Image.open(WORK / "input" / "arms" / f"{name}.png").convert("RGBA")).copy()
        assert rgba.shape[1::-1] == size, (name, rgba.shape, size)
        layers.append([name, rgba])  # 一番手前
    save(DST, size, layers)

    def comp(hide):
        bg = Image.new("RGBA", size, (205, 208, 214, 255))
        for n, rgba in layers:
            if n not in hide:
                bg.alpha_composite(Image.fromarray(rgba))
        return bg.convert("RGB").resize((size[0] // 2, size[1] // 2))
    views = [("下ろす(今)", comp(ARMS)),
             ("右 指さし", comp(["handwear-r", "arm_r_open", "arm_l_open"])),
             ("右 手のひら", comp(["handwear-r", "arm_r_point", "arm_l_open"])),
             ("両手 手のひら", comp(["handwear-r", "handwear-l", "arm_r_point"]))]
    w, h = views[0][1].size
    sheet = Image.new("RGB", (w * len(views), h), "white")
    for i, (_, im) in enumerate(views):
        sheet.paste(im, (i * w, 0))
    sheet.save(WORK / "secretary_psd" / "arms_check.png")
    print("書き出し:", DST)


if __name__ == "__main__":
    main()
