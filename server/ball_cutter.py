"""
球截图工具 - 点击球的中心截取球的图片并分析颜色
"""
import cv2
import numpy as np
import os
import time

# 球桌区域（从 simple_detector.py 复制）
TABLE_CORNERS = np.array([
    [50, 40],    # 左上
    [910, 40],   # 右上
    [910, 540],  # 右下
    [50, 540]    # 左下
], dtype=np.int32)

# 截图保存目录
OUTPUT_DIR = r"D:\CC\server\ball_cuts"
if not os.path.exists(OUTPUT_DIR):
    os.makedirs(OUTPUT_DIR)

# 点击位置列表
clicked_balls = []
counter = 0

def click_and_save(event, x, y, flags, param):
    """点击保存球的截图"""
    global clicked_balls, counter
    
    if event == cv2.EVENT_LBUTTONDOWN:
        # 检查是否在球桌区域内
        if cv2.pointPolygonTest(TABLE_CORNERS, (x, y), False) >= 0:
            clicked_balls.append((x, y))
            counter += 1
            
            # 保存截图（40x40像素区域）
            frame = param[0]
            x1, y1 = max(0, x - 20), max(0, y - 20)
            x2, y2 = min(frame.shape[1], x + 20), min(frame.shape[0], y + 20)
            
            ball_img = frame[y1:y2, x1:x2]
            filename = f"{OUTPUT_DIR}/ball_{counter}_{x}_{y}.jpg"
            cv2.imwrite(filename, ball_img)
            
            # 分析HSV
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            pixel_hsv = hsv[y, x]
            
            print(f"#{counter}: 坐标({x}, {y}) | HSV=({pixel_hsv[0]}, {pixel_hsv[1]}, {pixel_hsv[2]}) | 已保存: ball_{counter}_{x}_{y}.jpg")
            
            # 显示预览窗口
            preview = ball_img.copy()
            cv2.imshow(f'Ball #{counter}', preview)
        else:
            print(f"点击位置({x}, {y})不在球桌区域内")

def main():
    global clicked_balls
    video_path = r"D:\CC\server\billiard.mp4"
    cap = cv2.VideoCapture(video_path)
    
    print("=" * 60)
    print("球截图工具")
    print("=" * 60)
    print("操作说明:")
    print("  1. 点击视频中的球中心，保存球的截图")
    print("  2. 脚本会分析球的HSV值并保存到 D:\\CC\\server\\ball_cuts")
    print("  3. 找到满意的球后，关闭窗口")
    print("  4. 打开 D:\\CC\\server\\ball_cuts 文件夹，把截图发给我")
    print("=" * 60)
    
    # 读取第一帧
    ret, frame = cap.read()
    cap.release()
    
    if not ret:
        print("无法读取视频")
        return
    
    # 创建窗口
    window_name = "Click on balls to save (Press 'n' for next frame, 'q' to quit)"
    cv2.namedWindow(window_name)
    cv2.setMouseCallback(window_name, click_and_save, [frame.copy()])
    
    frame_copy = frame.copy()
    cap = cv2.VideoCapture(video_path)
    frame_num = 0
    
    while True:
        # 绘制球桌区域
        cv2.polylines(frame_copy, [TABLE_CORNERS], True, (0, 255, 0), 2)
        
        # 显示已点击的位置
        for i, (cx, cy) in enumerate(clicked_balls):
            cv2.circle(frame_copy, (cx, cy), 5, (0, 0, 255), -1)
            cv2.putText(frame_copy, f"#{i+1}", (cx+10, cy+10),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
        
        cv2.imshow(window_name, frame_copy)
        
        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            break
        elif key == ord('n'):
            # 下一帧
            ret, frame = cap.read()
            if not ret:
                cap.release()
                cap = cv2.VideoCapture(video_path)
                ret, frame = cap.read()
            frame_copy = frame.copy()
            frame_num += 1
            print(f"切换到帧 {frame_num}")
        elif key == ord('r'):
            # 重置
            clicked_balls = []
            frame_copy = frame.copy()
            print("已重置")
    
    cap.release()
    cv2.destroyAllWindows()
    
    print("\n" + "=" * 60)
    print(f"共保存了 {len(clicked_balls)} 个球的截图")
    print(f"截图保存在: {OUTPUT_DIR}")
    print("请把截图发给我，我来帮你分析颜色阈值")
    print("=" * 60)

if __name__ == '__main__':
    main()
