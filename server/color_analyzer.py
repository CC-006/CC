"""
颜色分析工具 - 分析视频中球的HSV颜色值
"""
import cv2
import numpy as np
import sys

def nothing(x):
    pass

def analyze_color(video_path):
    """分析视频帧中鼠标点击位置的HSV值"""
    cap = cv2.VideoCapture(video_path)
    ret, frame = cap.read()
    cap.release()
    
    if not ret:
        print(f"无法读取视频: {video_path}")
        return
    
    print(f"视频尺寸: {frame.shape[1]}x{frame.shape[0]}")
    
    # 创建窗口
    cv2.namedWindow('Color Analyzer')
    cv2.createTrackbar('H_Low', 'Color Analyzer', 0, 179, nothing)
    cv2.createTrackbar('H_High', 'Color Analyzer', 179, 179, nothing)
    cv2.createTrackbar('S_Low', 'Color Analyzer', 0, 255, nothing)
    cv2.createTrackbar('S_High', 'Color Analyzer', 255, 255, nothing)
    cv2.createTrackbar('V_Low', 'Color Analyzer', 0, 255, nothing)
    cv2.createTrackbar('V_High', 'Color Analyzer', 255, 255, nothing)
    
    # 默认阈值（扩展范围）
    cv2.setTrackbarPos('H_Low', 'Color Analyzer', 0)
    cv2.setTrackbarPos('H_High', 'Color Analyzer', 180)
    cv2.setTrackbarPos('S_Low', 'Color Analyzer', 30)
    cv2.setTrackbarPos('S_High', 'Color Analyzer', 255)
    cv2.setTrackbarPos('V_Low', 'Color Analyzer', 50)
    cv2.setTrackbarPos('V_High', 'Color Analyzer', 255)
    
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    
    while True:
        # 获取滑块值
        h_low = cv2.getTrackbarPos('H_Low', 'Color Analyzer')
        h_high = cv2.getTrackbarPos('H_High', 'Color Analyzer')
        s_low = cv2.getTrackbarPos('S_Low', 'Color Analyzer')
        s_high = cv2.getTrackbarPos('S_High', 'Color Analyzer')
        v_low = cv2.getTrackbarPos('V_Low', 'Color Analyzer')
        v_high = cv2.getTrackbarPos('V_High', 'Color Analyzer')
        
        # 创建掩码
        lower = np.array([h_low, s_low, v_low])
        upper = np.array([h_high, s_high, v_high])
        mask = cv2.inRange(hsv, lower, upper)
        
        # 显示结果
        cv2.imshow('Original', frame)
        cv2.imshow('Mask', mask)
        cv2.imshow('Result', cv2.bitwise_and(frame, frame, mask=mask))
        
        # 打印当前阈值
        print(f"\rHSV: H={h_low}-{h_high}, S={s_low}-{s_high}, V={v_low}-{v_high}", end='')
        
        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            print("\n\n检测到的阈值:")
            print(f"'{color_name}': ([{h_low}, {s_low}, {v_low}], [{h_high}, {s_high}, {v_high}], ID)")
            break
    
    cv2.destroyAllWindows()

if __name__ == '__main__':
    video_path = r"D:\CC\server\billiard.mp4"
    print("=" * 50)
    print("颜色分析工具")
    print("=" * 50)
    print("1. 拖动滑块调整HSV阈值")
    print("2. 找到能框住球的阈值范围")
    print("3. 按 'q' 退出并显示阈值")
    print("=" * 50)
    analyze_color(video_path)
