import cv2, sys, traceback, numpy as np
sys.path.insert(0, r'd:\CC\billiard_system')

try:
    from billiard_system import TableDetector, PocketDetector, BallDetector, Visualizer
    print("[OK]")

    cap = cv2.VideoCapture(r'd:\CC\2.mp4')
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    print(f"视频: {total}帧")

    td = TableDetector()
    pd = PocketDetector()
    bd = BallDetector(game_type='snooker', init_frames=10, tracking_mode=False)

    # 从 Frame 5000 开始初始化（球多的时候）
    start_frame = 5000
    print(f"\n=== 从 Frame {start_frame} 开始初始化 ===")
    for i in range(start_frame, start_frame + 20, 2):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ret, frame = cap.read()
        if not ret: break
        ti = td.detect(frame)
        pk = pd.detect(frame, ti)
        ti.pockets = pk
        balls = bd.detect(frame, ti)
        names = [b.color_name for b in balls]
        print(f"  Frame {i}: {len(balls)} balls -> {names}")

    print("\n=== 追踪阶段 ===")
    for i in range(start_frame + 20, start_frame + 60, 10):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ret, frame = cap.read()
        if not ret: break
        ti = td.detect(frame)
        pk = pd.detect(frame, ti)
        ti.pockets = pk
        balls = bd.detect(frame, ti)
        names = [b.color_name for b in balls]
        print(f"  Frame {i}: {len(balls)} balls -> {names}")

    cap.release()
    print("\n[DONE]")

except Exception as e:
    print(f"[ERROR] {e}")
    traceback.print_exc()
