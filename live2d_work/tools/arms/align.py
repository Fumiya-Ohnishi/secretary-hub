import sys, cv2, numpy as np
ref = cv2.imread(sys.argv[1]); gen = cv2.imread(sys.argv[2]); out = sys.argv[3]
# 顔・髪(上半分)だけで合わせる
mref = np.zeros(ref.shape[:2], np.uint8); mref[60:560, 380:900] = 255
mgen = np.zeros(gen.shape[:2], np.uint8); mgen[0:700, 250:1000] = 255
sift = cv2.SIFT_create(4000)
k1, d1 = sift.detectAndCompute(cv2.cvtColor(gen, cv2.COLOR_BGR2GRAY), mgen)
k2, d2 = sift.detectAndCompute(cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY), mref)
m = cv2.BFMatcher().knnMatch(d1, d2, k=2)
good = [a for a, b in m if a.distance < 0.75 * b.distance]
src = np.float32([k1[a.queryIdx].pt for a in good]); dst = np.float32([k2[a.trainIdx].pt for a in good])
M, inl = cv2.estimateAffinePartial2D(src, dst, ransacReprojThreshold=3)
print(len(good), int(inl.sum()), M.round(4).tolist())
w = cv2.warpAffine(gen, M, (ref.shape[1], ref.shape[0]), borderValue=(214, 210, 205))
cv2.imwrite(out, w); np.save(out + ".npy", M)
