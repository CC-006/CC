import torch
import cv2
import os
import numpy as np
from flask import Flask, render_template, request, jsonify, send_from_directory
import base64
from PIL import Image
import io

app = Flask(__name__)

# 使用 CPU 设备
DEVICE = torch.device("cpu")

class SimpleBallDetector:
    """简单的球检测器，使用颜色检测"""
    
    def __init__(self):
        self.ball_colors = {
            'white': (200, 200, 200),  # 母球
            'yellow': (0, 255, 255),
            'blue': (255, 0, 0),
            'red': (0, 0, 255),
            'purple': (128, 0, 128),
            'orange': (0, 165, 255),
            'green': (0, 128, 0),
            'brown': (42, 42, 93),
            'black': (0, 0, 0)
        }
    
    def detect(self, img):
        """检测球的位置"""
        balls = []
        ball_values = []
        
        # 转换为 HSV 空间
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        
        # 定义颜色范围检测球
        lower_white = np.array([0, 0, 200])
        upper_white = np.array([180, 20, 255])
        mask = cv2.inRange(hsv, lower_white, upper_white)
        
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if 500 < area < 10000:  # 过滤太小或太大的区域
                (x, y), radius = cv2.minEnclosingCircle(cnt)
                center = (int(x), int(y))
                radius = int(radius)
                if radius > 10:
                    balls.append(0)  # 假设是母球
                    ball_values.append([center[0], center[1], radius])
        
        return img, balls, ball_values


class SimpleHoleDetector:
    """简单的袋口检测器"""
    
    def __init__(self, img_width, img_height):
        # 基于标准台球桌比例估计袋口位置
        self.holes = [
            [int(img_width * 0.05), int(img_height * 0.05)],  # 左上
            [int(img_width * 0.5), int(img_height * 0.05)],   # 中上
            [int(img_width * 0.95), int(img_height * 0.05)],  # 右上
            [int(img_width * 0.05), int(img_height * 0.95)],  # 左下
            [int(img_width * 0.5), int(img_height * 0.95)],   # 中下
            [int(img_width * 0.95), int(img_height * 0.95)]   # 右下
        ]
        self.hole_radius = int(min(img_width, img_height) * 0.03)
    
    def get_holes(self):
        holes_list = [1, 2, 3, 4, 5, 6]
        holes_value = [[h[0], h[1], self.hole_radius] for h in self.holes]
        return holes_list, holes_value


def draw_line(img, x1, y1, x2, y2, r):
    """画平行线"""
    gen = ((x2-x1)**2 + (y2-y1)**2) ** 0.5
    if gen == 0:
        return img
    
    x3 = int(x1 - (y2-y1)*r/gen)
    y3 = int(y1 + (x2-x1)*r/gen)
    x4 = int(x2 - (y2-y1)*r/gen)
    y4 = int(y2 + (x2-x1)*r/gen)
    x5 = int(x1 + (y2-y1)*r/gen)
    y5 = int(y1 - (x2-x1)*r/gen)
    x6 = int(x2 + (y2-y1)*r/gen)
    y6 = int(y2 - (x2-x1)*r/gen)
    
    cv2.line(img, (x3, y3), (x4, y4), (255, 255, 255), 2)
    cv2.line(img, (x5, y5), (x6, y6), (255, 255, 255), 2)
    return img


def calculate_shot_path(ball1, ball2, hole):
    """计算击球路线"""
    x1, y1, r1 = ball1
    x2, y2, r2 = ball2
    x3, y3, r3 = hole
    
    # 目标球到袋口的线
    target_line = [(x2, y2), (x3, y3)]
    
    # 计算撞击点
    dx = x3 - x2
    dy = y3 - y2
    dist = (dx**2 + dy**2) ** 0.5
    if dist == 0:
        dist = 1
    
    impact_x = int(x3 + dx * (r1 + r2) / dist)
    impact_y = int(y3 + dy * (r1 + r2) / dist)
    
    # 母球到撞击点的线
    cue_line = [(x1, y1), (impact_x, impact_y)]
    
    return target_line, cue_line, (impact_x, impact_y)


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/upload', methods=['POST'])
def upload():
    if 'image' not in request.files:
        return jsonify({'error': '没有上传图片'}), 400
    
    file = request.files['image']
    if file.filename == '':
        return jsonify({'error': '没有选择文件'}), 400
    
    # 读取图片
    img_bytes = file.read()
    nparr = np.frombuffer(img_bytes, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    
    if img is None:
        return jsonify({'error': '无法解码图片'}), 400
    
    # 检测球
    detector = SimpleBallDetector()
    result_img, balllist, ballvalue = detector.detect(img.copy())
    
    # 检测袋口
    hole_detector = SimpleHoleDetector(img.shape[1], img.shape[0])
    holllist, hollvalue = hole_detector.get_holes()
    
    # 绘制检测结果
    for i, (ball_id, ball_val) in enumerate(zip(balllist, ballvalue)):
        cv2.circle(result_img, (int(ball_val[0]), int(ball_val[1])), int(ball_val[2]), (0, 255, 0), 2)
        cv2.putText(result_img, str(i), (int(ball_val[0])-10, int(ball_val[1])), 
                   cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
    
    for i, (hole_id, hole_val) in enumerate(zip(holllist, hollvalue)):
        cv2.circle(result_img, (int(hole_val[0]), int(hole_val[1])), int(hole_val[2]), (255, 0, 0), 2)
        cv2.putText(result_img, f'H{i+1}', (int(hole_val[0])-15, int(hole_val[1])), 
                   cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 0), 2)
    
    # 编码结果图片
    _, buffer = cv2.imencode('.jpg', result_img)
    img_base64 = base64.b64encode(buffer).decode('utf-8')
    
    return jsonify({
        'success': True,
        'image': img_base64,
        'balls': [{'id': i, 'x': v[0], 'y': v[1], 'r': v[2]} for i, v in zip(balllist, ballvalue)],
        'holes': [{'id': i, 'x': v[0], 'y': v[1], 'r': v[2]} for i, v in zip(holllist, hollvalue)]
    })


@app.route('/calculate', methods=['POST'])
def calculate():
    data = request.json
    cue_ball_id = data.get('cue_ball')
    target_ball_id = data.get('target_ball')
    hole_id = data.get('hole')
    
    balls = data.get('balls', [])
    holes = data.get('holes', [])
    
    if not all([cue_ball_id is not None, target_ball_id is not None, hole_id is not None]):
        return jsonify({'error': '参数不完整'}), 400
    
    # 获取球和袋口信息
    cue_ball = next((b for b in balls if b['id'] == cue_ball_id), None)
    target_ball = next((b for b in balls if b['id'] == target_ball_id), None)
    hole = next((h for h in holes if h['id'] == hole_id), None)
    
    if not all([cue_ball, target_ball, hole]):
        return jsonify({'error': '未找到指定的球或袋口'}), 400
    
    # 计算路线
    target_line, cue_line, impact_point = calculate_shot_path(
        [cue_ball['x'], cue_ball['y'], cue_ball['r']],
        [target_ball['x'], target_ball['y'], target_ball['r']],
        [hole['x'], hole['y'], hole['r']]
    )
    
    return jsonify({
        'success': True,
        'target_line': [{'x': p[0], 'y': p[1]} for p in target_line],
        'cue_line': [{'x': p[0], 'y': p[1]} for p in cue_line],
        'impact_point': {'x': impact_point[0], 'y': impact_point[1]}
    })


if __name__ == '__main__':
    os.makedirs('uploads', exist_ok=True)
    app.run(host='0.0.0.0', port=5000, debug=False)