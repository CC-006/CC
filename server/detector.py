"""
简化版台球检测脚本 - 用于快速测试
使用颜色检测，无需训练模型
"""
import cv2
import numpy as np
import socket
import json
import time
import threading

# 台球颜色HSV范围 - 中式八球
# HSV: H(色相0-180), S(饱和度0-255), V(亮度0-255)
# ★ 绿色球使用极高S下限(S>110)，因为绿色桌布反射到球上的"半绿色"饱和度通常在30-90
# 真正的绿球球体表面饱和度在110-200范围，远高于桌布反射
# ★ 蓝色球同样提高S下限
BALL_COLORS = {
    'cue': ([0, 0, 175], [180, 25, 255], 'cue_ball'),      # 白色母球 (S收紧到25)
    'yellow': ([20, 85, 100], [40, 255, 255], 1),          # 1号黄
    'blue': ([95, 70, 50], [135, 255, 230], 2),             # ★ 2号蓝: S下限从90降到70，V下限从60降到50
    'red': ([0, 100, 100], [10, 255, 255], 3),              # 3号红
    'purple': ([130, 60, 60], [160, 255, 255], 4),         # 4号紫
    'orange': ([10, 100, 100], [25, 255, 255], 5),          # 5号橙
    'green': ([42, 90, 35], [85, 255, 210], 6),            # ★ 6号绿: S下限从125降到90，V下限从40降到35
    'brown': ([10, 50, 40], [30, 150, 120], 7),             # 7号棕
    'black': ([0, 0, 0], [180, 255, 50], 8),                # 8号黑
}

# 台球颜色 (BGR格式，用于显示)
BALL_BGR = {
    'cue_ball': (255, 255, 255),
    1: (0, 255, 255),      # 黄
    2: (255, 0, 0),       # 蓝
    3: (0, 0, 255),       # 红
    4: (128, 0, 128),     # 紫
    5: (0, 165, 255),     # 橙
    6: (0, 255, 0),       # 绿
    7: (42, 42, 165),     # 棕
    8: (0, 0, 0),         # 黑
}

class BilliardDetector:
    def __init__(self, video_path=None):
        self.video_path = video_path
        self.cap = None
        self.frame_count = 0
        
        # 球桌区域标定 (视频帧中的台球桌4个角点)
        # 已根据 D:\CC\server\billiard.mp4 (960x544) 标定
        self.table_corners = np.array([
            [70, 60],    # 左上
            [890, 60],   # 右上
            [890, 520],  # 右下
            [70, 520]    # 左下
        ], dtype=np.float32)
        self.table_width = 820
        self.table_height = 460
        
        # 袋口位置 (标定后的台球桌，6个袋口)
        self.pockets = [
            (0, 0), (410, 0), (820, 0),
            (0, 460), (410, 460), (820, 460)
        ]
        self.pocket_radius = 20
        
        # 球半径 (像素，透视变换后的坐标)
        self.ball_radius = 12
        
        # 跟踪器
        self.tracked_balls = {}
        
    def set_table_corners(self, corners):
        """设置球桌4个角点 [左上, 右上, 右下, 左下]"""
        self.table_corners = np.array(corners, dtype=np.float32)
        
    def perspective_transform(self, point):
        """将视频中的点映射到球桌坐标"""
        if self.table_corners is None:
            return point
            
        # 计算透视变换矩阵
        dst_points = np.array([
            [0, 0],
            [self.table_width, 0],
            [self.table_width, self.table_height],
            [0, self.table_height]
        ], dtype=np.float32)
        
        M = cv2.getPerspectiveTransform(self.table_corners, dst_points)
        
        # 应用变换
        point_h = np.array([[point[0], point[1], 1]], dtype=np.float32).T
        transformed = M @ point_h
        x = float(transformed[0, 0] / transformed[2, 0])
        y = float(transformed[1, 0] / transformed[2, 0])
        
        return (int(x), int(y))
        
    def detect_circles(self, frame):
        """检测圆形物体"""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (9, 9), 2)
        
        circles = cv2.HoughCircles(
            gray, 
            cv2.HOUGH_GRADIENT, 
            dp=1, 
            minDist=30,
            param1=50, 
            param2=30,
            minRadius=10,
            maxRadius=30
        )
        
        return circles
        
    def detect_balls_by_color(self, frame, show=False):
        """通过颜色检测球（带去重：同一位置只保留最佳匹配，并过滤半绿误判）"""
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        
        # 第一步：收集所有候选（含像素级别的颜色置信度）
        all_candidates = []  # (x, y, radius, ball_id, color_name, confidence, pixel_count)
        
        for color_name, (lower, upper, ball_id) in BALL_COLORS.items():
            lower = np.array(lower)
            upper = np.array(upper)
            
            mask = cv2.inRange(hsv, lower, upper)
            
            # 形态学处理
            kernel = np.ones((5, 5), np.uint8)
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
            
            # 找轮廓
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            
            for cnt in contours:
                area = cv2.contourArea(cnt)
                if area > 50 and area < 3000:  # 面积筛选
                    (x, y), radius = cv2.minEnclosingCircle(cnt)
                    if radius > 5 and radius < 40:  # 半径范围
                        # 计算圆形度
                        circle_area = np.pi * radius * radius
                        if circle_area > 0:
                            circularity = area / circle_area
                            if circularity > 0.5:
                                # 计算颜色纯度：区域内匹配像素的占比
                                x1, y1 = max(0, int(x) - int(radius)), max(0, int(y) - int(radius))
                                x2, y2 = min(frame.shape[1], int(x) + int(radius)), min(frame.shape[0], int(y) + int(radius))
                                roi_mask = mask[y1:y2, x1:x2]
                                if roi_mask.size > 0:
                                    color_purity = np.sum(roi_mask > 0) / roi_mask.size
                                else:
                                    color_purity = 0
                                
                                # ★ 绿色/蓝色候选：球体光照模型 + BGR通道 + 白色排除 + 饱和度对比
                                # 
                                # 根本性方案：用径向亮度梯度区分3D球体和2D桌布平面
                                # 真球有中心→边缘的连续亮度渐变，桌布反射区域亮度均匀
                                if color_name in ('green', 'blue'):
                                    roi_hsv_ball = hsv[y1:y2, x1:x2]
                                    roi_bgr_ball = frame[y1:y2, x1:x2]
                                    if roi_hsv_ball.size > 0 and roi_bgr_ball.size > 0:
                                        # 白色占比
                                        white_pct = np.mean(
                                            (roi_hsv_ball[:, :, 1] < 45) & (roi_hsv_ball[:, :, 2] > 175)
                                        )
                                        # ★ 宽松白占比（半色球白面被绿光照亮后 S 升高 V 降低）
                                        loose_white_pct = np.mean(
                                            (roi_hsv_ball[:, :, 1] < 80) & (roi_hsv_ball[:, :, 2] > 130)
                                        )
                                        # 浅色占比（S<70, V>130 —— 白球被绿光照亮后的特征）
                                        light_pct = np.mean(
                                            (roi_hsv_ball[:, :, 1] < 70) & (roi_hsv_ball[:, :, 2] > 130)
                                        )
                                        # BGR通道中位数
                                        b_med = np.median(roi_bgr_ball[:, :, 0])
                                        g_med = np.median(roi_bgr_ball[:, :, 1])
                                        r_med = np.median(roi_bgr_ball[:, :, 2])
                                        # 球区域饱和度
                                        ball_s = np.median(roi_hsv_ball[:, :, 1])
                                        
                                        # ★ BGR三通道均衡检测：母球被绿光照亮后三通道接近
                                        # 真绿球G>>R且G>>B，三通道不均衡
                                        q_max = max(r_med, g_med, b_med)
                                        q_min = min(r_med, g_med, b_med)
                                        bgr_balanced = False
                                        if q_max > 0 and (q_max - q_min) / q_max < 0.18:
                                            bgr_balanced = True  # 三通道接近→偏白/灰→非绿球
                                        if r_med > 0 and (g_med - r_med) / r_med < 0.03:
                                            bgr_balanced = True  # G不突出于R→非绿球
                                        
                                        # ★ 球体光照模型：径向亮度梯度验证
                                        roi_gray = cv2.cvtColor(roi_bgr_ball, cv2.COLOR_BGR2GRAY).astype(np.float32)
                                        sphere_ok = False
                                        if roi_gray.size > 25:
                                            gh, gw = roi_gray.shape[:2]
                                            gcy, gcx = gh / 2.0, gw / 2.0
                                            yy_g, xx_g = np.ogrid[:gh, :gw]
                                            dist_g = np.sqrt((xx_g - gcx)**2 + (yy_g - gcy)**2)
                                            max_d = int(radius) * 0.88
                                            valid = dist_g <= max_d
                                            if np.sum(valid) > 10:
                                                inner_px = roi_gray[(dist_g <= max_d * 0.30) & valid]
                                                outer_px = roi_gray[(dist_g > max_d * 0.65) & valid]
                                                if len(inner_px) > 2 and len(outer_px) > 2:
                                                    v_inner = np.median(inner_px)
                                                    v_outer = np.median(outer_px)
                                                    gradient = v_inner - v_outer
                                                    # ★ 收紧：从>8提到>15，真绿球有显著渐变，母球也有渐变但较弱
                                                    sphere_ok = (gradient > 15)
                                        
                                        # 背景桌布饱和度（外围环带）
                                        bg_s = ball_s
                                        bg_r = int(radius) + 14
                                        bgy1, bgy2 = max(0, int(y) - bg_r), min(frame.shape[0], int(y) + bg_r)
                                        bgx1, bgx2 = max(0, int(x) - bg_r), min(frame.shape[1], int(x) + bg_r)
                                        if bgy2 > bgy1 and bgx2 > bgx1:
                                            bg_roi_hsv = hsv[bgy1:bgy2, bgx1:bgx2]
                                            bh_bg, bw_bg = bg_roi_hsv.shape[:2]
                                            bcy_bg, bcx_bg = bh_bg // 2, bw_bg // 2
                                            byy_bg, bxx_bg = np.ogrid[:bh_bg, :bw_bg]
                                            bdist_bg = np.sqrt((bxx_bg - bcx_bg)**2 + (byy_bg - bcy_bg)**2)
                                            bg_ring = (bdist_bg > int(radius) + 2) & (bdist_bg <= bg_r)
                                            bg_px = bg_roi_hsv[bg_ring]
                                            if len(bg_px) > 15:
                                                bg_s = np.median(bg_px[:, 1])
                                        
                                        # ★ 其他色相区域检测（半黄球/半蓝球排除）
                                        # 半色球的白色面被绿桌布照亮后H偏绿，但有色面仍是真实颜色
                                        yellow_pct = np.mean(
                                            (roi_hsv_ball[:, :, 0] > 22) & (roi_hsv_ball[:, :, 0] <= 40) &
                                            (roi_hsv_ball[:, :, 1] > 55)
                                        )
                                        blue_in_green_pct = np.mean(
                                            (roi_hsv_ball[:, :, 0] > 88) & (roi_hsv_ball[:, :, 0] <= 138) &
                                            (roi_hsv_ball[:, :, 1] > 55)
                                        )
                                        red_purple_pct = np.mean(
                                            ((roi_hsv_ball[:, :, 0] <= 18) | (roi_hsv_ball[:, :, 0] >= 148)) &
                                            (roi_hsv_ball[:, :, 1] > 55)
                                        )
                                        other_color_pct = yellow_pct + blue_in_green_pct + red_purple_pct
                                        # BGR其他通道突出
                                        bgr_other = False
                                        if b_med > 0 and (b_med - g_med) / max(b_med, 1) > 0.06:
                                            bgr_other = True  # B突出→蓝球
                                        if r_med > 0 and g_med > 0 and b_med > 0:
                                            rg_ratio = r_med / max(g_med, 1)
                                            if 0.82 < rg_ratio < 1.18 and (r_med - b_med) / max(r_med, 1) > 0.12:
                                                bgr_other = True  # R≈G且B低→黄球

                                        if color_name == 'green':
                                            # 排除条件（半绿特征，任一满足即跳过）：
                                            # 1. 不是球体（无径向亮度渐变）
                                            # 2. 白色太多（白球/花色球白面）
                                            # 3. 浅色太多（被绿光照亮的白球）
                                            # 4. BGR三通道均衡（白球被绿光照亮）
                                            # 5. G通道不够突出(g-rb <= 5)：半绿（从8降到5）
                                            # 6. 饱和度与桌布太接近(差<15)：半绿（从20降到15）
                                            # 7. 鲜艳绿太少(vivid < 0.03)：半绿（从0.06降到0.03）
                                            # 8. 存在其他色相区域（半黄/半蓝等花色球）
                                            skip = False
                                            if not sphere_ok:
                                                skip = True
                                            if white_pct > 0.15:
                                                skip = True
                                            if light_pct > 0.50:
                                                skip = True  # ★ 浅色太多→被照亮的白球
                                            if bgr_balanced:
                                                skip = True  # ★ BGR均衡→非绿球
                                            if (g_med - max(r_med, b_med)) <= 5:
                                                skip = True
                                            if ball_s - bg_s < 15:
                                                skip = True
                                            # 鲜艳绿色占比（降低阈值）
                                            vivid_pct = np.mean(
                                                (roi_hsv_ball[:, :, 0] > 42) & (roi_hsv_ball[:, :, 0] <= 85) &
                                                (roi_hsv_ball[:, :, 1] > 70)
                                            )
                                            if vivid_pct < 0.03:
                                                skip = True
                                            # ★ 新增：存在其他色相区域 → 半色球，非绿球
                                            if other_color_pct > 0.06 and white_pct > 0.05:
                                                skip = True
                                            if yellow_pct > 0.04 and light_pct > 0.25:
                                                skip = True  # 有黄+浅色→半黄球
                                            if blue_in_green_pct > 0.04 and light_pct > 0.25:
                                                skip = True  # 有蓝+浅色→半蓝球
                                            if bgr_other and light_pct > 0.15:
                                                skip = True  # BGR其他突出+浅色→非绿球
                                            if skip:
                                                continue
                                            # ★ 新增：宽松白+有色混合 → 半色球，非绿球
                                            if loose_white_pct > 0.12 and loose_white_pct < 0.85 and \
                                               ((yellow_pct + blue_in_green_pct + red_purple_pct) > 0.03):
                                                continue  # 半白半色特征+有其他颜色→半色球
                                        elif color_name == 'blue':
                                            skip = False
                                            if not sphere_ok:
                                                skip = True
                                            if white_pct > 0.15:
                                                skip = True
                                            if light_pct > 0.45:
                                                skip = True  # ★ 浅色太多→被照亮的白球
                                            if bgr_balanced:
                                                skip = True  # ★ BGR均衡→非蓝球
                                            if (b_med - max(r_med, g_med)) <= 5:
                                                skip = True
                                            if ball_s - bg_s < 15:
                                                skip = True
                                            if skip:
                                                continue
                                
                                # 综合置信度 = 圆形度 * 颜色纯度
                                combined_confidence = circularity * color_purity
                                
                                all_candidates.append((
                                    int(x), int(y), int(radius),
                                    ball_id if isinstance(ball_id, int) else 0,
                                    color_name, combined_confidence, area
                                ))
        
        # 第二步：去重 —— 同一位置（圆心距离 < 半径的一半）只保留置信度最高的
        all_candidates.sort(key=lambda c: c[5], reverse=True)  # 按置信度降序
        
        detected_balls = []
        used_positions = []
        
        for cx, cy, cr, ball_id, color_name, conf, area in all_candidates:
            # 检查是否与已有球重叠
            is_duplicate = False
            for ux, uy, ur in used_positions:
                dist = np.sqrt((cx - ux)**2 + (cy - uy)**2)
                if dist < (cr + ur) * 0.6:  # 圆心距 < 半径和的60%
                    is_duplicate = True
                    break
            
            if not is_duplicate:
                # 转换到球桌坐标
                table_pos = self.perspective_transform((cx, cy))
                
                detected_balls.append({
                    'id': ball_id,
                    'x': table_pos[0],
                    'y': table_pos[1],
                    'vx': 0,
                    'vy': 0,
                    'pocketed': self._is_in_pocket(table_pos),
                    'confidence': conf,
                    'color': color_name
                })
                used_positions.append((cx, cy, cr))
                
                if show:
                    cv2.circle(frame, (cx, cy), cr, BALL_BGR.get(ball_id, (128, 128, 128)), 2)
                    cv2.putText(frame, f"{ball_id}", (cx-5, cy+5),
                               cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)
        
        return detected_balls
        
    def _is_in_pocket(self, pos):
        """检查是否在袋口"""
        for px, py in self.pockets:
            dist = np.sqrt((pos[0] - px)**2 + (pos[1] - py)**2)
            if dist < self.pocket_radius:
                return True
        return False
        
    def track_balls(self, detections):
        """简单跟踪：基于ID匹配"""
        for ball in detections:
            ball_id = ball['id']
            if ball_id in self.tracked_balls:
                prev = self.tracked_balls[ball_id]
                ball['vx'] = ball['x'] - prev['x']
                ball['vy'] = ball['y'] - prev['y']
            self.tracked_balls[ball_id] = {'x': ball['x'], 'y': ball['y']}
        return detections
        
    def process_frame(self, frame):
        """处理单帧"""
        self.frame_count += 1
        
        # 检测球
        balls = self.detect_balls_by_color(frame)
        
        # 跟踪
        balls = self.track_balls(balls)
        
        # 检查进袋
        for ball in balls:
            ball['pocketed'] = self._is_in_pocket((ball['x'], ball['y']))
        
        return {
            'frame': self.frame_count,
            'balls': balls,
            'timestamp': int(time.time() * 1000)
        }
        
    def run_video(self, video_path=None):
        """从视频文件运行"""
        if video_path:
            self.cap = cv2.VideoCapture(video_path)
        elif self.video_path:
            self.cap = cv2.VideoCapture(self.video_path)
        else:
            print("请提供视频路径或使用摄像头")
            return
            
        print(f"开始处理视频: {video_path or self.video_path}")
        
        while True:
            ret, frame = self.cap.read()
            if not ret:
                print("视频结束")
                break
                
            result = self.process_frame(frame)
            
            # 显示
            cv2.imshow('Billiard Detection', frame)
            
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
                
            yield result
            
        self.cap.release()
        cv2.destroyAllWindows()
        
    def run_camera(self, camera_id=0):
        """从摄像头运行"""
        self.cap = cv2.VideoCapture(camera_id)
        print("开始摄像头检测，按 Q 退出")
        
        while True:
            ret, frame = self.cap.read()
            if not ret:
                break
                
            result = self.process_frame(frame)
            
            # 显示
            cv2.imshow('Billiard Detection', frame)
            
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
                
            yield result
            
        self.cap.release()
        cv2.destroyAllWindows()


class DetectionServer:
    """检测结果服务器 - 转发到小程序"""
    
    def __init__(self, host='localhost', port=8082):
        self.host = host
        self.port = port
        self.clients = []
        self.running = False
        
    def start(self, detector):
        """启动服务器"""
        self.running = True
        
        # 创建TCP服务器
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((self.host, self.port))
        server.listen(5)
        
        print(f"检测服务器启动: {self.host}:{self.port}")
        
        # 启动视频处理线程
        def process_loop():
            for result in detector.run_camera(0):  # 默认摄像头
                if not self.running:
                    break
                self.broadcast(result)
                
        thread = threading.Thread(target=process_loop)
        thread.daemon = True
        thread.start()
        
        # 接受客户端连接
        while self.running:
            try:
                server.settimeout(1.0)
                client, addr = server.accept()
                print(f"客户端连接: {addr}")
                self.clients.append(client)
            except socket.timeout:
                continue
            except Exception as e:
                if self.running:
                    print(f"连接错误: {e}")
                    
    def broadcast(self, data):
        """广播数据到所有客户端"""
        msg = json.dumps(data).encode('utf-8')
        
        disconnected = []
        for client in self.clients:
            try:
                # 添加长度前缀
                length = len(msg)
                client.send(length.to_bytes(4, 'big'))
                client.send(msg)
            except:
                disconnected.append(client)
                
        for client in disconnected:
            self.clients.remove(client)
            try:
                client.close()
            except:
                pass
                
    def stop(self):
        """停止服务器"""
        self.running = False
        for client in self.clients:
            client.close()
        self.clients.clear()


def create_test_data():
    """创建测试数据 - 不依赖视频"""
    import math
    
    balls = [
        {'id': 0, 'x': 150, 'y': 200, 'vx': 0, 'vy': 0, 'pocketed': False},  # 母球
        {'id': 1, 'x': 520, 'y': 180, 'vx': 0, 'vy': 0, 'pocketed': False},  # 1号
        {'id': 2, 'x': 520, 'y': 220, 'vx': 0, 'vy': 0, 'pocketed': False},  # 2号
        {'id': 3, 'x': 560, 'y': 160, 'vx': 0, 'vy': 0, 'pocketed': False},  # 3号
        {'id': 8, 'x': 560, 'y': 200, 'vx': 0, 'vy': 0, 'pocketed': False},  # 8号
    ]
    
    return balls


def demo_server():
    """演示模式 - 模拟检测数据"""
    print("演示模式：模拟台球运动")
    
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(('localhost', 8082))
    server.listen(5)
    print("演示服务器启动: localhost:8082")
    
    # 初始化球位置
    balls = create_test_data()
    frame = 0
    
    # 主球速度
    vx, vy = 5, 0
    
    while True:
        try:
            server.settimeout(1.0)
            client, addr = server.accept()
            print(f"客户端连接: {addr}")
            
            while True:
                frame += 1
                
                # 更新母球位置
                balls[0]['x'] += vx
                balls[0]['y'] += vy
                
                # 边界反弹
                if balls[0]['x'] < 50 or balls[0]['x'] > 750:
                    vx = -vx
                if balls[0]['y'] < 50 or balls[0]['y'] > 350:
                    vy = -vy
                    
                # 模拟碰撞
                if 490 < balls[0]['x'] < 570 and 140 < balls[0]['y'] < 240:
                    # 碰撞！交换速度
                    for ball in balls[1:]:
                        ball['vx'] = vx * 0.8
                        ball['vy'] = (ball['y'] - balls[0]['y']) * 0.1
                        
                # 更新所有球速度（摩擦力）
                for ball in balls:
                    ball['x'] += ball.get('vx', 0)
                    ball['y'] += ball.get('vy', 0)
                    ball['vx'] = ball.get('vx', 0) * 0.99
                    ball['vy'] = ball.get('vy', 0) * 0.99
                    
                data = {
                    'frame': frame,
                    'balls': balls,
                    'timestamp': int(time.time() * 1000)
                }
                
                msg = json.dumps(data).encode('utf-8')
                length = len(msg)
                client.send(length.to_bytes(4, 'big'))
                client.send(msg)
                
                time.sleep(0.05)  # 20fps
                
        except socket.timeout:
            continue
        except Exception as e:
            print(f"错误: {e}")
            
    server.close()


if __name__ == '__main__':
    import sys
    
    if len(sys.argv) > 1:
        if sys.argv[1] == '--demo':
            demo_server()
        elif sys.argv[1] == '--video':
            # 视频检测模式
            video_path = r"D:\CC\server\billiard.mp4"
            print(f"使用视频: {video_path}")
            detector = BilliardDetector(video_path)
            for result in detector.run_video(video_path):
                print(f"帧 {result['frame']}: {len(result['balls'])} 个球")
        else:
            detector = BilliardDetector(sys.argv[1])
            for result in detector.run_video(sys.argv[1]):
                print(result)
    else:
        # 默认演示模式
        print("启动演示模式...")
        print("将模拟数据发送到 localhost:8082")
        demo_server()
