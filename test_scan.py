import cv2, sys
sys.path.insert(0, r'd:\CC\billiard_system')
from billiard_system import TableDetector, PocketDetector, BallDetector

cap = cv2.VideoCapture(r'd:\CC\2.mp4')
total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
fps = cap.get(cv2.CAP_PROP_FPS)
print(f"Video: {total} frames, FPS: {fps}")

td = TableDetector()
pd = PocketDetector()
bd = BallDetector(game_type='snooker')

best = -1; bc = 0
# 扫描前 3000 帧
for i in range(0, min(3000, total), 50):
    cap.set(cv2.CAP_PROP_POS_FRAMES, i)
    ret, frame = cap.read()
    if not ret: break
    ti = td.detect(frame)
    pk = pd.detect(frame, ti)
    ti.pockets = pk
    balls = bd.detect(frame, ti)
    if len(balls) > bc:
        bc = len(balls); best = i
    if len(balls) >= 8:
        print(f"Frame {i}: {len(balls)} balls")
cap.release()
print(f'\nBest: frame {best}, {bc} balls')
