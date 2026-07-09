import cv2, sys
sys.path.insert(0, r'd:\CC\billiard_system')
from billiard_system import TableDetector, PocketDetector, BallDetector

# 测试修改后的 snooker 检测
cap = cv2.VideoCapture(r'd:\CC\2.mp4')
td = TableDetector()
pd = PocketDetector()
bd = BallDetector(game_type='snooker')

# 扫描前 3000 帧找球最多的初始帧
best = -1; bc = 0
for i in range(0, min(3000, 14788), 30):
    cap.set(cv2.CAP_PROP_POS_FRAMES, i)
    ret, frame = cap.read()
    if not ret: break
    ti = td.detect(frame)
    pk = pd.detect(frame, ti)
    ti.pockets = pk
    balls = bd.detect(frame, ti)
    if len(balls) > bc:
        bc = len(balls); best = i
    if len(balls) >= 12:
        print(f"Frame {i}: {len(balls)} balls")
        for b in balls:
            print(f"  {b.color_name} ({b.ball_type}): ({b.x:.0f},{b.y:.0f}) conf={b.confidence:.2f}")
cap.release()
print(f'\nBest: frame {best}, {bc} balls')

# 在最佳帧做详细分析
cap2 = cv2.VideoCapture(r'd:\CC\2.mp4')
cap2.set(cv2.CAP_PROP_POS_FRAMES, best)
ret, frame = cap2.read()
if ret:
    ti = td.detect(frame)
    pk = pd.detect(frame, ti)
    ti.pockets = pk
    balls = bd.detect(frame, ti)
    print(f'\n=== Frame {best} 详细结果 ===')
    print(f'检测到 {len(balls)} 个球:')
    
    types = {}
    for b in balls:
        t = b.ball_type
        types[t] = types.get(t, 0) + 1
        print(f"  {b.color_name} [{b.ball_type}]: pos=({b.x:.0f},{b.y:.0f}) r={b.radius:.0f} conf={b.confidence:.2f}")
    print(f'\n类型统计: {types}')
cap2.release()
