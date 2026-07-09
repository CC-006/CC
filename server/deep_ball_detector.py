"""
深度学习特征匹配台球检测器
使用预训练MobileNetV2提取特征 + 颜色分析进行球分类
"""
import cv2
import numpy as np
from pathlib import Path

# ========== 球桌区域标定 ==========
TABLE_CORNERS = np.array([
    [1237, 165], [2597, 173], [3638, 1694], [13, 1655]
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


class DeepBallClassifier:
    """深度学习球分类器"""
    
    def __init__(self):
        self.templates = {}
        self.dl_model = None
        self.dl_layer = None
        self._init_deep_model()
        self._load_templates()
    
    def _init_deep_model(self):
        """初始化深度学习模型"""
        try:
            print("正在加载MobileNetV2深度特征提取模型...")
            self.dl_model = cv2.dnn.readNetFromTensorflow(
                'mobilenet_v2.pb' if Path('mobilenet_v2.pb').exists() else ''
            )
        except Exception:
            pass
        
        try:
            from torchvision.models import mobilenet_v2, MobileNet_V2_Weights
            print("正在加载PyTorch MobileNetV2...")
            self.dl_model = mobilenet_v2(weights=MobileNet_V2_Weights.DEFAULT)
            self.dl_model.eval()
            self.dl_model.classifier = nn.Identity()
            print("PyTorch MobileNetV2加载成功!")
        except ImportError:
            try:
                import torch
                import torch.nn as nn
                from torchvision.models import mobilenet_v2, MobileNet_V2_Weights
                print("正在加载PyTorch MobileNetV2...")
                self.dl_model = mobilenet_v2(weights=MobileNet_V2_Weights.DEFAULT)
                self.dl_model.eval()
                self.dl_model.classifier = nn.Identity()
                print("PyTorch MobileNetV2加载成功!")
            except ImportError:
                print("警告: PyTorch未安装，将使用OpenCV DNN备选")
                try:
                    self.dl_model = cv2.dnn.readNetFromONNX('mobilenetv2.onnx')
                    self.dl_layer = 'layer_19'
                except:
                    print("警告: 深度学习模型加载失败，将使用传统特征匹配")
                    self.dl_model = None
        except Exception as e:
            print(f"深度学习模型加载失败: {e}")
            self.dl_model = None
    
    def _extract_dl_features(self, img):
        """提取深度学习特征"""
        if self.dl_model is None:
            return None
        
        try:
            import torch
            from torchvision import transforms
            
            # 预处理
            transform = transforms.Compose([
                transforms.ToTensor(),
                transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])
            ])
            
            # 转换为RGB并调整大小
            img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            img_rgb = cv2.resize(img_rgb, (224, 224))
            
            # 转换为tensor
            tensor = transform(img_rgb).unsqueeze(0)
            
            # 提取特征
            with torch.no_grad():
                features = self.dl_model(tensor)
            
            return features.squeeze().numpy()
        except Exception as e:
            return None
    
    def _load_templates(self):
        """加载球模板"""
        print("加载模板...")
        for ball_id, path in TEMPLATE_PATHS.items():
            img = cv2.imread(path)
            if img is None:
                continue
            
            target = 80
            h, w = img.shape[:2]
            scale = target / max(h, w)
            img = cv2.resize(img, (int(w * scale), int(h * scale)))
            
            # 提取深度特征
            dl_features = self._extract_dl_features(img)
            
            # 分析传统特征
            features = self._analyze_ball_features(img, ball_id)
            features['dl_features'] = dl_features
            
            self.templates[ball_id] = features
            
            print(f"  {ball_id}号: {features['type']}, H={features['main_h']}" +
                  (" [DL特征]" if dl_features is not None else ""))
    
    def _analyze_ball_features(self, img, ball_id):
        """分析球的传统特征"""
        h, w = img.shape[:2]
        cy, cx = h // 2, w // 2
        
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
        
        is_stripe = ball_id >= 9
        center_hsv = hsv[cy, cx]
        main_h = int(center_hsv[0])
        main_s = int(center_hsv[1])
        main_v = int(center_hsv[2])
        
        # 条纹分析
        stripe_score = self._analyze_stripe_pattern(hsv, gray)
        
        if main_s < 50 and main_v > 170:
            ball_type = 'white'
        elif main_v < 80:
            ball_type = 'black'
        elif is_stripe:
            ball_type = 'stripe'
        else:
            ball_type = 'solid'
        
        # 计算颜色直方图
        hist = cv2.calcHist([hsv], [0], None, [180], [0, 180]).flatten()
        hist = hist / (hist.sum() + 1e-7)
        
        return {
            'img': img,
            'hsv': hsv,
            'gray': gray,
            'hist': hist,
            'has_center': has_center_circle,
            'is_stripe': is_stripe,
            'stripe_score': stripe_score,
            'main_h': main_h,
            'main_s': main_s,
            'main_v': main_v,
            'type': ball_type
        }
    
    def _analyze_stripe_pattern(self, hsv, gray):
        """分析条纹图案"""
        h, w = hsv.shape[:2]
        
        # 检测白色区域比例
        _, white_mask = cv2.threshold(gray, 200, 255, cv2.THRESH_BINARY)
        white_ratio = np.sum(white_mask > 0) / (h * w)
        
        # 检测中间色带
        center_y = h // 2
        center_strip = hsv[center_y-10:center_y+10, :, :]
        avg_s = np.mean(center_strip[:, :, 1])
        avg_v = np.mean(center_strip[:, :, 2])
        
        # 条纹球中间应该是白色
        stripe_score = white_ratio * 100 + (100 - avg_s) * 0.5
        
        return stripe_score
    
    def classify_ball(self, ball_roi):
        """
        深度学习增强的球分类
        返回: (ball_id, confidence, scores)
        """
        if not self.templates or ball_roi.size == 0:
            return None
        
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
        
        # 颜色直方图
        ball_hist = cv2.calcHist([ball_hsv], [0], None, [180], [0, 180]).flatten()
        ball_hist = ball_hist / (ball_hist.sum() + 1e-7)
        
        # 条纹分析
        ball_stripe_score = self._analyze_stripe_pattern(ball_hsv, ball_gray)
        
        center_hsv = ball_hsv[cy, cx]
        ball_h, ball_s, ball_v = int(center_hsv[0]), int(center_hsv[1]), int(center_hsv[2])
        
        # 深度学习特征
        ball_dl_features = self._extract_dl_features(ball)
        
        scores = {}
        
        for ball_id, template in self.templates.items():
            score = 0
            
            # 1. 中心圆匹配 (权重: 25)
            if has_center == template['has_center']:
                score += 25
            
            # 2. 颜色匹配 - HSV (权重: 35)
            h_diff = min(abs(ball_h - template['main_h']), 180 - abs(ball_h - template['main_h']))
            s_diff = abs(ball_s - template['main_s'])
            v_diff = abs(ball_v - template['main_v'])
            
            if h_diff < 15:
                h_score = 25 - h_diff * 1.5
            else:
                h_score = max(0, 15 - h_diff * 0.5)
            
            s_score = max(0, 20 - s_diff // 4)
            v_score = max(0, 15 - v_diff // 6)
            score += h_score + s_score + v_score
            
            # 3. 直方图相似度 (权重: 20)
            hist_sim = cv2.compareHist(ball_hist.astype(np.float32), 
                                       template['hist'].astype(np.float32),
                                       cv2.HISTCMP_CORREL)
            score += max(0, hist_sim * 20)
            
            # 4. 条纹模式匹配 (权重: 15)
            stripe_diff = abs(ball_stripe_score - template['stripe_score'])
            stripe_score_val = max(0, 15 - stripe_diff * 0.1)
            score += stripe_score_val
            
            # 5. 深度学习特征相似度 (权重: 25)
            if ball_dl_features is not None and template['dl_features'] is not None:
                dl_sim = np.dot(ball_dl_features, template['dl_features']) / (
                    np.linalg.norm(ball_dl_features) * np.linalg.norm(template['dl_features']) + 1e-7
                )
                score += max(0, dl_sim * 25)
            else:
                # 回退到整体颜色相似度
                ball_color = np.mean(ball, axis=(0, 1))
                template_color = np.mean(template['img'], axis=(0, 1))
                color_diff = np.linalg.norm(ball_color - template_color) / 255
                score += (1 - min(color_diff, 1)) * 20
            
            scores[ball_id] = score
        
        if not scores:
            return None
        
        best_id = max(scores, key=scores.get)
        best_score = scores[best_id]
        
        # 阈值
        if best_score > 60:
            confidence = min(best_score / 120, 1.0)
            return best_id, confidence, scores
        
        return None
    
    def detect_in_frame(self, frame, corners):
        """检测帧中的球"""
        detected = []
        orig_h, orig_w = frame.shape[:2]
        
        frame_small = cv2.resize(frame, (int(orig_w * SCALE), int(orig_h * SCALE)))
        corners_small = (corners * SCALE).astype(np.int32)
        
        gray = cv2.cvtColor(frame_small, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (7, 7), 2)
        
        circles = cv2.HoughCircles(
            gray,
            cv2.HOUGH_GRADIENT,
            dp=1,
            minDist=int(50 * SCALE),
            param1=40,
            param2=25,
            minRadius=int(25 * SCALE),
            maxRadius=int(70 * SCALE)
        )
        
        if circles is not None:
            circles = np.uint16(np.around(circles))
            
            for circle in circles[0, :]:
                cx, cy, r = circle
                
                if cv2.pointPolygonTest(corners_small, (cx, cy), False) < 0:
                    continue
                
                orig_cx, orig_cy = int(cx / SCALE), int(cy / SCALE)
                orig_r = int(r / SCALE)
                
                x1, y1 = max(0, orig_cx - orig_r - 5), max(0, orig_cy - orig_r - 5)
                x2, y2 = min(orig_w, orig_cx + orig_r + 5), min(orig_h, orig_cy + orig_r + 5)
                
                if x2 <= x1 or y2 <= y1:
                    continue
                
                ball_roi = frame[y1:y2, x1:x2]
                
                if ball_roi.size == 0:
                    continue
                
                result = self.classify_ball(ball_roi)
                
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
    print("深度学习增强台球检测器")
    print("检测方法: Hough圆检测 + 颜色直方图 + 条纹分析")
    print("=" * 50)
    
    classifier = DeepBallClassifier()
    
    print("=" * 50)
    print("快捷键: q=退出 s=保存 d=调试")
    print("=" * 50)
    
    transform_matrix = get_transform_matrix(TABLE_CORNERS, TABLE_WIDTH, TABLE_HEIGHT)
    
    frame_count = 0
    fps_start_time = time.time()
    fps = 0
    debug_mode = False
    
    cv2.namedWindow('Deep Ball Detection', cv2.WINDOW_NORMAL)
    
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
        
        balls = classifier.detect_in_frame(frame, TABLE_CORNERS)
        
        for ball in balls:
            table_pos = perspective_transform_point((ball['screen_x'], ball['screen_y']), transform_matrix)
            ball['x'] = table_pos[0]
            ball['y'] = table_pos[1]
        
        display = draw_detection(frame, balls, TABLE_CORNERS, debug=debug_mode)
        
        cv2.putText(display, f"帧: {frame_count} | 球数: {len(balls)} | FPS: {fps:.1f}",
                   (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
        
        if debug_mode:
            cv2.putText(display, "[调试模式]", (10, 80),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        
        cv2.imshow('Deep Ball Detection', display)
        
        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            break
        elif key == ord('s'):
            cv2.imwrite(f'D:/CC/server/deep_frame_{frame_count}.png', display)
            print(f"截图已保存")
        elif key == ord('d'):
            debug_mode = not debug_mode
            print(f"调试模式: {'开启' if debug_mode else '关闭'}")
    
    cap.release()
    cv2.destroyAllWindows()


if __name__ == '__main__':
    main()
