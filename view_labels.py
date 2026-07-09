"""
将手动标注结果推送到浏览器页面查看
用法: python view_labels.py 视频路径 --labels 标注JSON路径 [--fps 2]

前提: 终端1先启动 node server\server.js，浏览器打开小程序页面
"""

import cv2
import json
import os
import sys
import time
import base64
import argparse
import asyncio
import numpy as np

COLOR_BGR = {
    "W": (255, 255, 255), "8": (50, 50, 50),
    "R": (0, 0, 255), "HR": (0, 0, 255),
    "Y": (0, 215, 235), "HY": (0, 215, 235),
    "G": (0, 128, 48), "HG": (0, 128, 48),
    "B": (192, 48, 48), "HB": (192, 48, 48),
    "O": (48, 128, 224), "HO": (48, 128, 224),
    "P": (160, 128, 224), "HP": (160, 128, 224),
    "Br": (19, 69, 139), "HBr": (19, 69, 139),
    "Pu": (160, 48, 128), "HPu": (160, 48, 128),
    "NEW": (128, 128, 128),
}

COLOR_HEX = {
    "W": "#FFFFFF", "8": "#101010",
    "R": "#D03030", "HR": "#D03030",
    "Y": "#E0D030", "HY": "#E0D030",
    "G": "#308030", "HG": "#308030",
    "B": "#3030C0", "HB": "#3030C0",
    "O": "#E08030", "HO": "#E08030",
    "P": "#E080B0", "HP": "#E080B0",
    "Br": "#8B4513", "HBr": "#8B4513",
    "Pu": "#8030A0", "HPu": "#8030A0",
}

COLOR_FULL_NAME = {
    "W": "白球(母球)", "8": "黑八",
    "R": "红球", "HR": "半红", "Y": "黄球", "HY": "半黄",
    "G": "绿球", "HG": "半绿", "B": "蓝球", "HB": "半蓝",
    "O": "橙球", "HO": "半橙", "P": "粉球", "HP": "半粉",
    "Br": "棕球", "HBr": "半棕",
}


def load_labels(json_path):
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return {int(k): v for k, v in data.items()}


def draw_labels(frame, labels):
    """在帧上绘制标注球"""
    vis = frame.copy()
    radius = 20
    for (x, y, name, btype) in labels:
        color = COLOR_BGR.get(name, (0, 255, 0))
        thick = 3 if btype == "solid" else 2
        # 画圆
        cv2.circle(vis, (x, y), radius, color, thick)
        cv2.circle(vis, (x, y), 3, color, -1)
        # 标签
        label_text = name
        (tw, th), _ = cv2.getTextSize(label_text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(vis, (x - tw//2 - 4, y - radius - th - 8),
                      (x + tw//2 + 4, y - radius), (0, 0, 0), -1)
        cv2.putText(vis, label_text, (x - tw//2, y - radius - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    return vis


def encode_frame(vis_frame, fidx, fps, labels, corners=None, pockets_data=None):
    """编码为浏览器接收的JSON格式，坐标映射到800x400俯视图"""
    preview_h = 720
    preview_w = int(vis_frame.shape[1] * preview_h / vis_frame.shape[0])
    preview = cv2.resize(vis_frame, (preview_w, preview_h))
    _, buf = cv2.imencode('.jpg', preview, [cv2.IMWRITE_JPEG_QUALITY, 90])
    b64 = base64.b64encode(buf).decode('utf-8')

    # 构建球数据（坐标映射到俯视图）
    balls_data = []
    video_w, video_h = vis_frame.shape[1], vis_frame.shape[0]
    for i, (x, y, name, btype) in enumerate(labels):
        if name == "NEW":
            continue
        full_name = COLOR_FULL_NAME.get(name, name)
        color_hex = COLOR_HEX.get(name, "#888888")
        # 映射到800x400
        tx, ty = map_pixel_to_table(x, y, corners, video_w, video_h)
        balls_data.append({
            "id": i, "x": round(tx, 1), "y": round(ty, 1),
            "radius": 18,
            "color": color_hex,
            "colorName": full_name,
            "ballType": btype,
            "confidence": 1.0,
            "pocketed": False
        })

    # 袋口坐标也映射到800x400
    pockets_out = []
    if pockets_data:
        for p in pockets_data:
            px, py = map_pixel_to_table(p["x"], p["y"], corners, video_w, video_h)
            pockets_out.append({
                "id": p["id"], "x": round(px, 1), "y": round(py, 1),
                "radius": 18, "position": p["position"]
            })
    else:
        # 默认6个袋口（800x400坐标系）
        pockets_out = [
            {"id": 0, "x": 0, "y": 0, "radius": 18, "position": "top_left"},
            {"id": 1, "x": 400, "y": 0, "radius": 18, "position": "top_center"},
            {"id": 2, "x": 800, "y": 0, "radius": 18, "position": "top_right"},
            {"id": 3, "x": 800, "y": 400, "radius": 18, "position": "bottom_right"},
            {"id": 4, "x": 400, "y": 400, "radius": 18, "position": "bottom_center"},
            {"id": 5, "x": 0, "y": 400, "radius": 18, "position": "bottom_left"},
        ]

    # tableInfo
    if corners and len(corners) >= 4:
        center_x = sum(c[0] for c in corners) / len(corners)
        center_y = sum(c[1] for c in corners) / len(corners)
        table_info = {
            "corners": [[round(c[0], 1), round(c[1], 1)] for c in corners],
            "center": [round(center_x, 1), round(center_y, 1)],
            "width": 800, "height": 400
        }
    else:
        table_info = {"corners": [], "center": [0, 0], "width": 800, "height": 400}

    return {
        "type": "frame",
        "frameNumber": fidx,
        "timestamp": round(fidx / fps, 2),
        "gameType": "chinese_eight",
        "originalImage": b64,
        "processedImage": b64,
        "videoWidth": preview.shape[1],
        "videoHeight": preview.shape[0],
        "balls": balls_data,
        "pockets": pockets_out,
        "tableInfo": table_info,
        "engineState": "manual",
        "serverTimestamp": int(time.time() * 1000)
    }


async def send_frames(ws_url, frames_data, fps):
    """通过一个持久的WebSocket连接发送所有帧，按指定fps控制速度"""
    import websockets
    interval = 1.0 / max(fps, 1.0)
    async with websockets.connect(ws_url, ping_interval=None, max_size=10*1024*1024) as ws:
        for i, frame_data in enumerate(frames_data):
            json_str = json.dumps(frame_data, ensure_ascii=False)
            await ws.send(json_str)
            if i % 10 == 0:
                print(f"  已发送 {i+1}/{len(frames_data)} 帧", end="\r")
            await asyncio.sleep(interval)


def detect_table(video_path, frame_idx):
    """检测桌面和袋口，返回 table_info 和 pockets"""
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "billiard_system"))
        from billiard_system import TableDetector, PocketDetector

        cap = cv2.VideoCapture(video_path)
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret, frame = cap.read()
        cap.release()
        if not ret:
            return None, []

        table_detector = TableDetector()
        table_info = table_detector.detect(frame)
        pocket_detector = PocketDetector()
        pockets = pocket_detector.detect(frame, table_info)
        return table_info, pockets
    except Exception as e:
        print(f"  [桌面检测失败] {e}")
        return None, []


# 视频尺寸缓存（用于回退映射）
_video_size_cache = {}

def order_corners(pts):
    """将4个点按 [左上, 右上, 右下, 左下] 排序"""
    pts = np.array(pts, dtype=np.float32)
    pts = pts[np.argsort(pts[:, 0])]
    left = pts[:2]
    right = pts[2:]
    left = left[np.argsort(left[:, 1])]
    right = right[np.argsort(right[:, 1])]
    return np.array([left[0], right[0], right[1], left[1]], dtype=np.float32)

def map_pixel_to_table(x, y, corners, video_w=None, video_h=None):
    """将视频像素坐标映射到 800x400 俯视图坐标"""
    if corners and len(corners) >= 4:
        try:
            src = order_corners(corners)
            dst = np.array([[0, 0], [800, 0], [800, 400], [0, 400]], dtype=np.float32)
            M = cv2.getPerspectiveTransform(src, dst)
            pt = np.array([[[x, y]]], dtype=np.float32)
            mapped = cv2.perspectiveTransform(pt, M)
            return mapped[0][0][0], mapped[0][0][1]
        except Exception as e:
            print(f"  [透视变换失败] {e}, 使用线性映射回退")
    # 线性回退：根据视频宽高映射到 800x400
    if video_w and video_h and video_w > 0 and video_h > 0:
        tx = x / video_w * 800
        ty = y / video_h * 400
        return max(0, min(800, tx)), max(0, min(400, ty))
    return x, y


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("video", help="视频路径")
    parser.add_argument("--labels", required=True, help="标注JSON路径")
    parser.add_argument("--fps", type=float, default=30, help="推送帧率(默认30)")
    parser.add_argument("--host", default="127.0.0.1", help="服务器地址")
    parser.add_argument("--port", type=int, default=8081, help="服务器端口")
    args = parser.parse_args()

    labels = load_labels(args.labels)
    frame_list = sorted(labels.keys())

    print(f"标注文件: {args.labels}")
    print(f"标注帧数: {len(frame_list)} 帧")
    print(f"目标帧率: {args.fps} FPS")
    print(f"服务器: ws://{args.host}:{args.port}")
    print(f"\n{'='*60}")
    print("确保终端1已启动: node server\\server.js")
    print("浏览器打开小程序页面接收标注视图")
    print(f"{'='*60}\n")

    try:
        import websockets
    except ImportError:
        print("需要安装 websockets: pip install websockets")
        return

    cap = cv2.VideoCapture(args.video)
    video_fps = cap.get(cv2.CAP_PROP_FPS)
    interval = 1.0 / max(args.fps, 1.0)

    # 预编码所有帧
    print("正在编码所有标注帧...")
    all_frames_data = []
    for i, fidx in enumerate(frame_list):
        cap.set(cv2.CAP_PROP_POS_FRAMES, fidx)
        ret, frame = cap.read()
        if not ret:
            continue
        vis = draw_labels(frame, labels[fidx])
        data = encode_frame(vis, fidx, video_fps, labels[fidx])
        all_frames_data.append(data)
        if (i + 1) % 50 == 0:
            print(f"  已编码 {i+1}/{len(frame_list)} 帧")
    cap.release()
    print(f"编码完成: {len(all_frames_data)} 帧\n")

    # 推送到浏览器
    print("开始推送到浏览器...")
    ws_url = f"ws://{args.host}:{args.port}/ws"

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    try:
        loop.run_until_complete(send_frames(ws_url, all_frames_data, args.fps))
    except Exception as e:
        print(f"推送错误: {e}")

    loop.close()
    print("\n推送完成")


if __name__ == "__main__":
    main()
