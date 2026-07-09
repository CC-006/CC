"""
简化版台球检测 - 只检测指定球桌区域
使用掩码排除其他球桌
"""
import cv2
import numpy as np

# ============================================
# 配置区域 - 请根据你的视频修改以下坐标
# ============================================

# 目标球桌的4个角点（4K分辨率 - 已标定）
TABLE_CORNERS = np.array([
    [1134, 344],    # 左上
    [2384, 360],   # 右上
    [3256, 1674],  # 右下
    [42, 1656]    # 左下
], dtype=np.int32)

# 台球桌尺寸（变换后的坐标空间）
TABLE_WIDTH = 3214
TABLE_HEIGHT = 1330

# 袋口位置
POCKETS = [(0, 0), (410, 0), (820, 0), (0, 460), (410, 460), (820, 460)]
POCKET_RADIUS = 20

# ============================================

def create_table_mask(frame_shape):
    """创建球桌区域掩码"""
    mask = np.zeros(frame_shape[:2], dtype=np.uint8)
    cv2.fillPoly(mask, [TABLE_CORNERS], 255)
    return mask

def perspective_transform(point):
    """将视频中的点映射到球桌坐标"""
    src_points = TABLE_CORNERS.astype(np.float32)
    dst_points = np.array([
        [0, 0],
        [TABLE_WIDTH, 0],
        [TABLE_WIDTH, TABLE_HEIGHT],
        [0, TABLE_HEIGHT]
    ], dtype=np.float32)
    
    M = cv2.getPerspectiveTransform(src_points, dst_points)
    point_h = np.array([[point[0], point[1], 1]], dtype=np.float32).T
    transformed = M @ point_h
    x = int(transformed[0, 0] / transformed[2, 0])
    y = int(transformed[1, 0] / transformed[2, 0])
    return (x, y)

# 中式八球颜色HSV范围（根据截图优化）
BALL_COLOR_RANGES = {
    'cue':    {'name': '白球',   'lower': [0, 0, 200],     'upper': [180, 30, 255]},
    'yellow': {'name': '1号黄',  'lower': [20, 80, 100],   'upper': [40, 255, 255]},
    'blue':   {'name': '2号蓝',  'lower': [90, 80, 80],    'upper': [130, 255, 255]},
    'red':    {'name': '3号红',  'lower': [0, 100, 80],    'upper': [15, 255, 255]},
    'purple': {'name': '4号紫',  'lower': [120, 60, 60],   'upper': [160, 255, 255]},
    'orange': {'name': '5号橙',  'lower': [10, 100, 100],  'upper': [25, 255, 255]},
    'green':  {'name': '6号绿',  'lower': [35, 50, 50],    'upper': [85, 255, 255]},
    'brown':  {'name': '7号棕',  'lower': [10, 60, 40],    'upper': [25, 150, 120]},
    'black':  {'name': '8号黑',  'lower': [0, 0, 0],       'upper': [180, 255, 50]},
}

def detect_balls(frame):
    """检测球桌区域内的所有球"""
    detected = []
    h, w = frame.shape[:2]
    
    # 创建掩码
    mask = create_table_mask((h, w))
    
    # 转HSV
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    
    # 排除绿色台面（更精确的范围）
    mask_table = cv2.inRange(hsv, np.array([35, 40, 40]), np.array([85, 180, 180]))
    mask_not_table = cv2.bitwise_not(mask_table)
    
    # 检测所有彩色球（高饱和度区域）
    mask_color = cv2.inRange(hsv, np.array([0, 60, 60]), np.array([180, 255, 255]))
    mask_color = cv2.bitwise_and(mask_color, mask_not_table)  # 排除台面
    
    # 检测白色球
    mask_white = cv2.inRange(hsv, np.array([0, 0, 180]), np.array([180, 40, 255]))
    
    # 检测黑色球
    mask_black = cv2.inRange(hsv, np.array([0, 0, 0]), np.array([180, 255, 60]))
    
    # 合并掩码
    combined_mask = mask_color | mask_white | mask_black
    combined_mask = cv2.bitwise_and(combined_mask, mask)  # 只保留球桌区域
    
    # 形态学处理
    kernel = np.ones((5, 5), np.uint8)
    combined_mask = cv2.morphologyEx(combined_mask, cv2.MORPH_CLOSE, kernel)
    combined_mask = cv2.morphologyEx(combined_mask, cv2.MORPH_OPEN, kernel)
    
    # 找轮廓
    contours, _ = cv2.findContours(combined_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    
    ball_id = 0
    for cnt in contours:
        area = cv2.contourArea(cnt)
        if 500 < area < 50000:  # 4K分辨率，面积更大
            (x, y), radius = cv2.minEnclosingCircle(cnt)
            if 30 < radius < 120:  # 4K分辨率，半径更大
                # 圆形度检查
                circle_area = np.pi * radius * radius
                circularity = area / circle_area if circle_area > 0 else 0
                
                if circularity > 0.5:
                    # 检查是否在球桌区域内
                    if cv2.pointPolygonTest(TABLE_CORNERS, (x, y), False) >= 0:
                        table_pos = perspective_transform((int(x), int(y)))
                        
                        # 判断颜色
                        pixel_hsv = hsv[int(y), int(x)]
                        h, s, v = pixel_hsv
                        
                        if s < 40 and v > 180:
                            color = 'white'
                            ball_num = 0
                        elif v < 60:
                            color = 'black'
                            ball_num = 8
                        elif 20 <= h <= 40:
                            color = 'yellow'
                            ball_num = 1
                        elif 90 <= h <= 130:
                            color = 'blue'
                            ball_num = 2
                        elif (0 <= h <= 15) or (165 <= h <= 180):
                            color = 'red'
                            ball_num = 3
                        elif 120 <= h <= 160:
                            color = 'purple'
                            ball_num = 4
                        elif 10 <= h <= 25:
                            color = 'orange'
                            ball_num = 5
                        elif 35 <= h <= 85:
                            color = 'green'
                            ball_num = 6
                        else:
                            color = 'unknown'
                            ball_num = -1
                        
                        detected.append({
                            'id': ball_num if ball_num >= 0 else ball_id,
                            'x': table_pos[0],
                            'y': table_pos[1],
                            'vx': 0,
                            'vy': 0,
                            'pocketed': False,
                            'color': color
                        })
                        ball_id += 1
                        
                        # 画框和标注
                        cv2.circle(frame, (int(x), int(y)), int(radius), (0, 255, 0), 2)
                        label = f"#{ball_num}" if ball_num >= 0 else f"#{ball_id}"
                        cv2.putText(frame, label, (int(x)-15, int(y)-10),
                                   cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
    
    return detected

def main():
    video_path = r"D:\CC\server\billiard.mp4"
    cap = cv2.VideoCapture(video_path)
    
    print("=" * 50)
    print("台球检测 - 只检测指定球桌区域")
    print("=" * 50)
    print(f"球桌角点: {TABLE_CORNERS.tolist()}")
    print("按 'q' 退出，按 'p' 暂停")
    print("=" * 50)
    
    frame_count = 0
    paused = False
    
    while True:
        if not paused:
            ret, frame = cap.read()
            if not ret:
                print("视频结束")
                break
            frame_count += 1
        
        # 画出球桌区域
        cv2.polylines(frame, [TABLE_CORNERS], True, (0, 255, 0), 2)
        
        # 检测球
        balls = detect_balls(frame)
        
        # 显示信息
        cv2.putText(frame, f"Frame: {frame_count} | Balls: {len(balls)}", 
                   (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
        
        cv2.imshow('Billiard Detection', frame)
        
        key = cv2.waitKey(1 if not paused else 0) & 0xFF
        if key == ord('q'):
            break
        elif key == ord('p'):
            paused = not paused
            print(f"{'暂停' if paused else '继续'}")
    
    cap.release()
    cv2.destroyAllWindows()

if __name__ == '__main__':
    main()
