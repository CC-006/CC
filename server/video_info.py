"""
检查视频详细信息
"""
import cv2

video_path = r"D:\CC\server\billiard.mp4"
cap = cv2.VideoCapture(video_path)

if cap.isOpened():
    print("=" * 50)
    print("视频信息")
    print("=" * 50)
    print(f"分辨率: {int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))} x {int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))}")
    print(f"总帧数: {int(cap.get(cv2.CAP_PROP_FRAME_COUNT))}")
    print(f"帧率: {cap.get(cv2.CAP_PROP_FPS)}")
    print(f"编码格式: {cap.get(cv2.CAP_PROP_FOURCC)}")
    print("=" * 50)
    
    # 读取几帧检查
    for i in range(3):
        ret, frame = cap.read()
        if ret:
            print(f"帧 {i+1} 实际尺寸: {frame.shape[1]} x {frame.shape[0]}")
else:
    print("无法打开视频")

cap.release()
