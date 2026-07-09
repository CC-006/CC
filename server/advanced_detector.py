"""
高级台球检测 - 增强版
结合：圆形检测 + 中心圆识别 + 颜色验证
"""
import cv2
import numpy as np

# ========== 球桌区域标定 ==========
TABLE_CORNERS = np.array([
    [1237, 165],
    [2597, 173],
    [3638, 1694],
    [13, 1655]
], dtype=np.int32)

TABLE_WIDTH = 2800
TABLE_HEIGHT = 1400
SCALE = 0.5

# 球的颜色 (BGR)
BALL_COLORS = {
    0:  (255, 255, 255, '母球'),
    1:  (0, 255, 255, '1号黄'),
    2:  (255, 0, 0, '2号蓝'),
    3:  (0, 0, 255, '3号红'),
    4:  (128, 0, 128, '4号紫'),
    5:  (0, 165, 255, '5号橙'),
    6:  (0, 255, 0, '6号绿'),
    7:  (42, 42, 165, '7号棕'),
    8:  (0, 0, 0, '8号黑'),
}

# 球的模板路径
TEMPLATE_PATHS = {
    0:  r"C:\Users\86189\AppData\Local\Temp\image_1777464123954.png",
    1:  r"C:\Users\86189\AppData\Local\Temp\image_1777464196554.png",
    2:  r"C:\Users\86189\AppData\Local\Temp\image_1777464236383.png",
    3:  r"C:\Users\86189\AppData\Local\Temp\image_1777464256665.png",
    4:  r"C:\Users\86189\AppData\Local\Temp\image_1777464291886.png",
    5:  r"C:\Users\86189\AppData\Local\Temp\image_1777464313520.png",
    6:  r"C:\Users\86189\AppData\Local\Temp\image_1777464340522.png",
    7:  r"C:\Users\86189\AppData\Local\Temp\image_1777464360173.png",
    8:  r"C:\Users\86189\AppData\Local\Temp\image_1777464391100.png",
    9:  r"C:\Users\86189\AppData\Local\Temp\image_1777464443798.png",
    10: r"C:\Users\86189\AppData\Local\Temp\image_1777464472634.png",
    11: r"C:\Users\86189\AppData\Local\Temp\image_1777464507776.png",
    12: r"C:\Users\86189\AppData\Local\Temp\image_1777464542419.png",
    13: r"C:\Users\86189\AppData\Local\Temp\image_1777464591090.png",
    14: r"C:\Users\86189\AppData\Local\Temp\image_1777464632323.png",
    15: r"C:\Users\86189\AppData\Local\Temp\image_1777464662642.png",
}


class BallAnalyzer:
    """球的综合分析器"""
    
    def __init__(self):
        self.templates = {}
        self._load_templates()
        
    def _load_templates(self):
        """加载模板并分析"""
        print("加载模板...")
        for ball_id, path in TEMPLATE_PATHS.items():
            img = cv2.imread(path)
            if img is None:
                continue
            
            # 归一化大小
            target = 80
            h, w = img.shape[:2]
            scale = target / max(h, w)
            img = cv2.resize(img, (int(w * scale), int(h * scale)))
            
            # 分析球的特征
            features = self._analyze_ball_features(img, ball_id)
            self.templates[ball_id] = features
            
            print(f"  {ball_id}号: {features['type']}, 主色: H={features['main_h']}")
    
    def _analyze_ball_features(self, img, ball_id):
        """分析球的特征"""
        h, w = img.shape[:2]
        cy, cx = h // 2, w // 2
        
        # 转HSV
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        # 检测白色中心圆
        _, white_mask = cv2.threshold(gray, 180, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(white_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        has_center_circle = False
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area > 50 and area < w * h * 0.5:
                has_center_circle = True
                break
        
        # 判断条纹球
        is_stripe = ball_id >= 9
        
        # 主色调
        center_hsv = hsv[cy, cx]
        main_h = int(center_hsv[0])
        main_s = int(center_hsv[1])
        main_v = int(center_hsv[2])
        
        # 判断球的类型
        if main_s < 50 and main_v > 170:
            ball_type = 'white'  # 白球
        elif main_v < 80:
            ball_type = 'black'  # 黑球
        elif is_stripe:
            ball_type = 'stripe'  # 条纹球
        else:
            ball_type = 'solid'  # 实心球
        
        return {
            'img': img,
            'hsv': hsv,
            'gray': gray,
            'has_center': has_center_circle,
            'is_stripe': is_stripe,
            'main_h': main_h,
            'main_s': main_s,
            'main_v': main_v,
            'type': ball_type
        }
    
    def match_ball(self, ball_roi):
        """
        综合匹配球
        返回: (ball_id, confidence)
        """
        if not self.templates or ball_roi.size == 0:
            return None
        
        # 归一化
        target = 80
        h, w = ball_roi.shape[:2]
        scale = target / max(h, w)
        ball = cv2.resize(ball_roi, (int(w * scale), int(h * scale)))
        
        h, w = ball.shape[:2]
        cy, cx = h // 2, w // 2
        
        ball_hsv = cv2.cvtColor(ball, cv2.COLOR_BGR2HSV)
        ball_gray = cv2.cvtColor(ball, cv2.COLOR_BGR2GRAY)
        
        # 检测白色中心圆
        _, white_mask = cv2.threshold(ball_gray, 180, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(white_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        has_center = False
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area > 30 and area < w * h * 0.5:
                has_center = True
                break
        
        # 球的HSV
        center_hsv = ball_hsv[cy, cx]
        ball_h, ball_s, ball_v = int(center_hsv[0]), int(center_hsv[1]), int(center_hsv[2])
        
        # 评分
        scores = {}
        
        for ball_id, template in self.templates.items():
            score = 0
            
            # 1. 中心圆匹配
            if has_center == template['has_center']:
                score += 30
            
            # 2. 颜色匹配 (HSV距离)
            h_diff = min(abs(ball_h - template['main_h']), 180 - abs(ball_h - template['main_h']))
            s_diff = abs(ball_s - template['main_s'])
            v_diff = abs(ball_v - template['main_v'])
            
            # 色相差权重
            if h_diff < 15:
                h_score = 40 - h_diff * 2
            else:
                h_score = max(0, 20 - h_diff)
            
            s_score = max(0, 30 - s_diff // 3)
            v_score = max(0, 20 - v_diff // 5)
            
            color_score = h_score + s_score + v_score
            score += color_score
            
            # 3. 整体颜色相似度
            ball_color = np.mean(ball, axis=(0, 1))
            template_color = np.mean(template['img'], axis=(0, 1))
            color_diff = np.linalg.norm(ball_color - template_color) / 255
            color_sim = (1 - min(color_diff, 1)) * 30
            score += color_sim
            
            # 4. 条纹类型匹配
            if ball_id >= 9 and has_center:
                # 条纹球应该有中心白色圆
                score += 10
            
            scores[ball_id] = score
        
        if not scores:
            return None
        
        best_id = max(scores, key=scores.get)
        best_score = scores[best_id]
        
        # 阈值
        if best_score > 50:
            confidence = min(best_score / 100, 1.0)
            return best_id, confidence, scores
        
        return None
    
    def detect_in_frame(self, frame, corners, scale=0.5):
        """检测帧中的球"""
        detected = []
        orig_h, orig_w = frame.shape[:2]
        
        if scale != 1.0:
            frame_small = cv2.resize(frame, (int(orig_w * scale), int(orig_h * scale)))
            corners_small = (corners * scale).astype(np.int32)
        else:
            frame_small = frame
            corners_small = corners.copy()
        
        gray = cv2.cvtColor(frame_small, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (7, 7), 2)
        
        circles = cv2.HoughCircles(
            gray, 
            cv2.HOUGH_GRADIENT, 
            dp=1, 
            minDist=int(50 * scale),
            param1=40, 
            param2=25,
            minRadius=int(25 * scale),
            maxRadius=int(70 * scale)
        )
        
        if circles is not None:
            circles = np.uint16(np.around(circles))
            
            for circle in circles[0, :]:
                cx, cy, r = circle
                
                if cv2.pointPolygonTest(corners_small, (cx, cy), False) < 0:
                    continue
                
                orig_cx, orig_cy = int(cx / scale), int(cy / scale)
                orig_r = int(r / scale)
                
                x1, y1 = max(0, orig_cx - orig_r - 5), max(0, orig_cy - orig_r - 5)
                x2, y2 = min(orig_w, orig_cx + orig_r + 5), min(orig_h, orig_cy + orig_r + 5)
                
                if x2 <= x1 or y2 <= y1:
                    continue
                
                ball_roi = frame[y1:y2, x1:x2]
                
                if ball_roi.size == 0:
                    continue
                
                result = self.match_ball(ball_roi)
                
                if result:
                    ball_id, confidence, scores = result
                    
                    detected.append({
                        'id': ball_id,
                        'screen_x': orig_cx,
                        'screen_y': orig_cy,
                        'radius': orig_r,
                        'confidence': confidence,
                        'scores': scores
                    })
        
        return detected


def get_transform_matrix(src_corners, dst_width, dst_height):
    src = src_corners.astype(np.float32)
    dst = np.array([[0, 0], [dst_width, 0], [dst_width, dst_height], [0, dst_height]], dtype=np.float32)
    return cv2.getPerspectiveTransform(src, dst)


def perspective_transform_point(point, M):
    pt = np.array([[point[0], point[1], 1]], dtype=np.float32).T
    transformed = M @ pt
    return (int(transformed[0, 0] / transformed[2, 0]), int(transformed[1, 0] / transformed[2, 0]))


def draw_detection(frame, balls, corners, debug=False):
    """绘制检测结果"""
    display = frame.copy()
    
    cv2.polylines(display, [corners], True, (0, 255, 0), 3)
    
    for ball in balls:
        ball_id = ball['id']
        base_id = ball_id - 8 if ball_id > 8 else ball_id
        color = BALL_COLORS.get(base_id, (0, 255, 0))[0]
        
        cv2.circle(display, (ball['screen_x'], ball['screen_y']), 
                  ball['radius'], color, 2)
        
        label = str(ball_id)
        if ball['id'] > 8:
            label = f"{ball_id-8}*"
        cv2.putText(display, label, 
                   (ball['screen_x']-10, ball['screen_y']+5),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        
        cv2.putText(display, f"{ball['confidence']:.0%}",
                   (ball['screen_x']-20, ball['screen_y']-ball['radius']-5),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)
        
        if debug:
            scores = ball['scores']
            top3 = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:3]
            top3_str = ' '.join([f"#{k}:{v:.0f}" for k, v in top3])
            cv2.putText(display, top3_str, 
                       (ball['screen_x']-40, ball['screen_y']+ball['radius']+20),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.3, (255, 255, 0), 1)
    
    return display


def main():
    import time
    
    video_path = r"D:\CC\server\billiard.mp4"
    cap = cv2.VideoCapture(video_path)
    
    print("=" * 50)
    print("高级台球检测 - 增强版")
    print("检测方法: 中心圆检测 + 颜色匹配")
    print("=" * 50)
    
    analyzer = BallAnalyzer()
    
    print("=" * 50)
    print("快捷键: q=退出 s=保存 d=调试")
    print("=" * 50)
    
    transform_matrix = get_transform_matrix(TABLE_CORNERS, TABLE_WIDTH, TABLE_HEIGHT)
    
    frame_count = 0
    fps_start_time = time.time()
    fps = 0
    debug_mode = False
    
    cv2.namedWindow('Billiard Detection', cv2.WINDOW_NORMAL)
    
    while True:
        ret, frame = cap.read()
        if not ret:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, frame = cap.read()
            if not ret:
                break
        
        frame_count += 1
        
        if frame_count % 30 == 0:
            elapsed = time.time() - fps_start_time
            fps = 30 / elapsed if elapsed > 0 else 0
            fps_start_time = time.time()
        
        balls = analyzer.detect_in_frame(frame, TABLE_CORNERS, scale=SCALE)
        
        for ball in balls:
            table_pos = perspective_transform_point((ball['screen_x'], ball['screen_y']), transform_matrix)
            ball['x'] = table_pos[0]
            ball['y'] = table_pos[1]
        
        display = draw_detection(frame, balls, TABLE_CORNERS, debug=debug_mode)
        
        cv2.putText(display, f"帧: {frame_count} | 球数: {len(balls)} | FPS: {fps:.1f}", 
                   (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
        
        if debug_mode:
            cv2.putText(display, "[调试模式 - 显示候选分数]", (10, 80),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        
        cv2.imshow('Billiard Detection', display)
        
        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            break
        elif key == ord('s'):
            cv2.imwrite(f'D:/CC/server/enhanced_frame_{frame_count}.png', display)
            print(f"截图已保存")
        elif key == ord('d'):
            debug_mode = not debug_mode
            print(f"调试模式: {'开启' if debug_mode else '关闭'}")
    
    cap.release()
    cv2.destroyAllWindows()


if __name__ == '__main__':
    main()