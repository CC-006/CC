"""
获取视频信息并保存第一帧用于标定
"""
import cv2

video_path = r"D:\CC\server\billiard.mp4"
cap = cv2.VideoCapture(video_path)

if not cap.isOpened():
    print(f"无法打开视频: {video_path}")
else:
    ret, frame = cap.read()
    if ret:
        print(f"视频尺寸: {frame.shape[1]}x{frame.shape[0]}")
        print(f"通道数: {frame.shape[2] if len(frame.shape) > 2 else 1}")
        
        # 保存第一帧
        output_path = r"D:\CC\server\frame1.jpg"
        cv2.imwrite(output_path, frame)
        print(f"已保存第一帧到: {output_path}")
        print("请查看这张图片，然后告诉我台球桌的4个角点坐标")
        print("格式: 左上角X,左上角Y 右上角X,右上角Y 右下角X,右下角Y 左下角X,左下角Y")
    else:
        print("无法读取视频帧")

cap.release()
