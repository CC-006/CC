import cv2, sys, numpy as np
sys.path.insert(0, r'd:\CC\billiard_system')
from billiard_system import TableDetector, PocketDetector, BallDetector, Visualizer

cap = cv2.VideoCapture(r'd:\CC\2.mp4')
td = TableDetector()
pd = PocketDetector()
bd = BallDetector(game_type='snooker')
viz = Visualizer()

# 测试多个帧
for test_frame in [350, 900, 1750, 2910]:
    cap.set(cv2.CAP_PROP_POS_FRAMES, test_frame)
    ret, frame = cap.read()
    if not ret: continue
    
    ti = td.detect(frame)
    pk = pd.detect(frame, ti)
    setattr(ti, 'pockets', pk)
    balls = bd.detect(frame, ti)
    
    # 统计类型
    types = {}
    for b in balls:
        t = b.ball_type
        types[t] = types.get(t, 0) + 1
    
    print(f"\nFrame {test_frame}: {len(balls)} balls | types: {types}")
    
    # 绘制
    annotated = viz.draw(frame, balls, pk, ti, 'snooker')
    cv2.imwrite(f'd:\\CC\\output\\frame{test_frame}_snooker.png', annotated)

cap.release()
print("\nDone!")
