import sys, cv2, numpy as np
from PIL import Image
gen = np.asarray(Image.open(sys.argv[1]).convert('RGB'))
poly = np.array(eval(sys.argv[2]), np.int32)   # 下の部分(上着ごと切る)
top_poly = np.array(eval(sys.argv[3]), np.int32)  # 上の部分(肌と袖口だけ)
out = sys.argv[4]
H, W = gen.shape[:2]
m = np.zeros((H, W), np.uint8); cv2.fillPoly(m, [poly], 255)
t = np.zeros((H, W), np.uint8); cv2.fillPoly(t, [top_poly], 255)
g = gen.astype(int)
skin = (g[..., 0] > 170) & (g[..., 0] - g[..., 2] > 12) & (g[..., 1] > 120)
cuff = (g.min(2) > 175) & (np.ptp(g, 2) < 40)
sk = ((skin | cuff) & (t > 0)).astype(np.uint8) * 255
sk = cv2.morphologyEx(sk, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
n, lab, st, _ = cv2.connectedComponentsWithStats(sk)
if n > 1: sk = (lab == 1 + np.argmax(st[1:, cv2.CC_STAT_AREA])).astype(np.uint8) * 255
cnts, _ = cv2.findContours(sk, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); sk[:] = 0; cv2.drawContours(sk, cnts, -1, 255, -1)
a = np.maximum(m, sk)
bg = (g.min(2) > 195) & (np.ptp(g, 2) < 16)
a[bg] = 0
a = cv2.morphologyEx(a, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
n, lab, st, _ = cv2.connectedComponentsWithStats((a > 0).astype(np.uint8))
if n > 1: a[lab != 1 + np.argmax(st[1:, cv2.CC_STAT_AREA])] = 0
a = cv2.GaussianBlur(a, (3, 3), 0)
Image.fromarray(np.dstack([gen, a]), 'RGBA').save(out)
print(cv2.boundingRect((a > 128).astype(np.uint8)))
