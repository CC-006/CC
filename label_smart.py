"""
智能预标注工具 —— 系统先自动识别，用户只需修正错误
用法: python label_smart.py 视频路径 [--yolo] [--frame N] [--labels 已有标注JSON]

操作:
  空格   暂停/播放
  N/P    下一帧/上一帧
  左键   点击球(选中/添加)
  右键   删除球
  数字键 修改选中球的颜色
  S      保存标注
  Q      退出

颜色: 1白 2黑 3红 4半红 5黄 6半黄 7绿 8半绿 9蓝 0半蓝
       A橙 B半橙 C粉 D半粉 E棕 F半棕
"""

import cv2
import json
import sys
import os
import argparse
import numpy as np
import time

COLOR_TYPES = {
    ord('1'): ("W", "白球(母球)", (255,255,255), "cue"),
    ord('2'): ("8", "黑八", (50,50,50), "black"),
    ord('3'): ("R", "红球", (0,0,255), "red"),
    ord('4'): ("HR", "半红", (0,0,255), "stripe"),
    ord('5'): ("Y", "黄球", (0,215,235), "solid"),
    ord('6'): ("HY", "半黄", (0,215,235), "stripe"),
    ord('7'): ("G", "绿球", (0,128,48), "solid"),
    ord('8'): ("HG", "半绿", (0,128,48), "stripe"),
    ord('9'): ("B", "蓝球", (192,48,48), "solid"),
    ord('0'): ("HB", "半蓝", (192,48,48), "stripe"),
    ord('a'): ("O", "橙球", (48,128,224), "solid"),
    ord('b'): ("HO", "半橙", (48,128,224), "stripe"),
    ord('c'): ("P", "粉球", (160,128,224), "solid"),
    ord('d'): ("HP", "半粉", (160,128,224), "stripe"),
    ord('e'): ("Br", "棕球", (19,69,139), "solid"),
    ord('f'): ("HBr", "半棕", (19,69,139), "stripe"),
}


def name_to_label(detected_name, detected_type):
    """系统识别名称 → 标注缩写"""
    mapping = {
        "白球(母球)": ("W", "cue"),
        "黑八": ("8", "black"),
        "红球": ("R", "red"),
        "半红": ("HR", "stripe"),
        "黄球": ("Y", "solid"),
        "半黄": ("HY", "stripe"),
        "绿球": ("G", "solid"),
        "半绿": ("HG", "stripe"),
        "蓝球": ("B", "solid"),
        "半蓝": ("HB", "stripe"),
        "橙球": ("O", "solid"),
        "半橙": ("HO", "stripe"),
        "粉球": ("P", "solid"),
        "半粉": ("HP", "stripe"),
        "棕球": ("Br", "solid"),
        "半棕": ("HBr", "stripe"),
        "紫球": ("Pu", "solid"),
        "半紫": ("HPu", "stripe"),
        "花色球": ("??", "stripe"),
        "全色球": ("??", "solid"),
        "待识别": ("??", "unknown"),
    }
    return mapping.get(detected_name, ("??", "unknown"))


def auto_detect_frame(system, cap, fidx, table_info=None):
    """对单帧自动识别，返回标注列表"""
    cap.set(cv2.CAP_PROP_POS_FRAMES, fidx)
    ret, frame = cap.read()
    if not ret:
        return [], None, None

    if table_info is None:
        table_info = system.table_detector.detect(frame)
        pockets = system.pocket_detector.detect(frame, table_info)
        table_info.pockets = pockets

    balls = system.ball_detector.detect(frame, table_info)
    labels = []
    for b in balls:
        name, btype = name_to_label(b.color_name, b.ball_type)
        labels.append([int(b.x), int(b.y), name, btype])
    return labels, frame, table_info


def draw_ui(img, labels, fidx, total, frame_source):
    """frame_source: 'auto'=系统识别, 'manual'=用户标注"""
    vis = img.copy()
    h, w = vis.shape[:2]

    # 顶栏
    overlay = vis.copy()
    cv2.rectangle(overlay, (0, 0), (w, 65), (40, 40, 40), -1)
    cv2.addWeighted(overlay, 0.6, vis, 0.4, 0, vis)

    source_text = "[AUTO]" if frame_source == 'auto' else "[MANUAL]"
    source_color = (0, 255, 200) if frame_source == 'auto' else (255, 200, 0)
    cv2.putText(vis, f"Frame {fidx}/{total}  {source_text}", (10, 22),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, source_color, 1)
    cv2.putText(vis, "[Space]暂停 [N/P]导航 [S]保存 [Q]退出 [R]重置",
                (10, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (200, 200, 200), 1)

    # 标注球
    radius = 18
    for (x, y, name, btype) in labels:
        color_map = {
            "W": (255, 255, 255), "8": (80, 80, 80), "R": (0, 0, 255),
            "HR": (0, 100, 255), "Y": (0, 215, 235), "HY": (0, 200, 220),
            "G": (0, 150, 50), "HG": (0, 180, 80), "B": (200, 50, 50),
            "HB": (220, 80, 80), "O": (30, 120, 220), "HO": (50, 150, 230),
            "P": (180, 120, 220), "HP": (200, 150, 230),
            "Br": (30, 60, 130), "HBr": (50, 80, 150),
            "??": (128, 128, 128),
        }
        color = color_map.get(name, (0, 255, 0))
        thick = 3 if btype == "solid" else 2
        cv2.circle(vis, (x, y), radius, color, thick)
        cv2.circle(vis, (x, y), 3, color, -1)
        (tw, th), _ = cv2.getTextSize(name, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        cv2.rectangle(vis, (x - tw//2 - 3, y - radius - th - 6),
                      (x + tw//2 + 3, y - radius), (0, 0, 0), -1)
        cv2.putText(vis, name, (x - tw//2, y - radius - 3),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)

    # 底栏
    panel_y = h - 90
    cv2.rectangle(overlay, (0, panel_y), (w, h), (40, 40, 40), -1)
    cv2.addWeighted(overlay, 0.7, vis, 0.3, 0, vis)
    cv2.putText(vis, "1白 2黑 3红 4半红 5黄 6半黄 7绿 8半绿 9蓝 0半蓝 A橙 B半橙 C粉 D半粉 E棕 F半棕",
                (10, panel_y + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (200, 200, 200), 1)
    cv2.putText(vis, f"球数:{len(labels)}  左键添加/选中  右键删除  [R]重置",
                (10, panel_y + 45), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (0, 255, 128), 1)

    return vis


def mouse_callback(event, x, y, flags, param):
    state = param
    if state['paused'] != True:
        return
    radius = 18

    if event == cv2.EVENT_LBUTTONDOWN:
        # 检查是否点击了已有球
        for i, (bx, by, bn, bt) in enumerate(state['labels']):
            if np.sqrt((x - bx)**2 + (y - by)**2) < radius:
                state['selected'] = i
                return
        # 新球
        state['labels'].append([x, y, "NEW", "solid"])
        state['selected'] = len(state['labels']) - 1
        state['is_manual'] = True

    elif event == cv2.EVENT_RBUTTONDOWN:
        for i, (bx, by, bn, bt) in enumerate(state['labels']):
            if np.sqrt((x - bx)**2 + (y - by)**2) < radius:
                state['labels'].pop(i)
                state['is_manual'] = True
                break


def load_all(path):
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            d = json.load(f)
        return {int(k): v for k, v in d.items()}
    return {}


def save_all(path, data):
    out = {str(k): v for k, v in data.items()}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"[保存] {len(out)} 帧 → {path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("video", help="视频路径")
    parser.add_argument("--yolo", action="store_true", help="启用YOLO")
    parser.add_argument("--frame", type=int, default=0, help="起始帧")
    parser.add_argument("--labels", default=None, help="已有标注JSON(继续编辑)")
    parser.add_argument("--step", type=int, default=1, help="导航步长（跳帧用，默认逐帧）")
    parser.add_argument("--every", type=int, default=10, help="每隔N帧自动识别一帧")
    args = parser.parse_args()

    cap = cv2.VideoCapture(args.video)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    print(f"视频: {total}帧, {fps:.1f}fps")

    # 加载识别系统
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "billiard_system"))
    from billiard_system import BilliardRecognitionSystem
    system = BilliardRecognitionSystem(args.video, output_dir="output",
                                        game_type="chinese_eight",
                                        init_frames=1, tracking_mode=False,
                                        use_yolo=args.yolo)

    # 加载已有标注
    save_path = args.labels or args.video.replace('.mp4', '_labels.json').replace('.avi', '_labels.json')
    all_labels = load_all(save_path)
    print(f"标注文件: {save_path} ({len(all_labels)} 帧已有标注)")

    # 自动识别的关键帧（每隔args.every帧）
    keyframes = set(range(0, total, args.every))
    table_info = None  # 复用桌面检测

    fidx = args.frame
    _, frame = cap.read()  # 读首帧
    if frame is None:
        print("无法读取视频")
        return

    # 获取当前帧数据
    if fidx in all_labels:
        labels = [[x, y, n, t] for x, y, n, t in all_labels[fidx]]
        is_manual = True
    else:
        labels, frame, table_info = auto_detect_frame(system, cap, fidx, table_info)
        is_manual = False

    state = {'labels': labels, 'selected': -1, 'paused': True, 'is_manual': is_manual}

    cv2.namedWindow("Smart Labeler")
    cv2.setMouseCallback("Smart Labeler", mouse_callback, state)

    print("\n[操作] 空格暂停  N/P导航  S保存  Q退出")
    print("       系统已自动预标注，点击球修改颜色，右键删除\n")

    while True:
        vis = draw_ui(frame, state['labels'], fidx, total,
                      "manual" if state['is_manual'] else "auto")
        cv2.imshow("Smart Labeler", vis)
        key = cv2.waitKeyEx(30)  # 支持上下箭头等扩展键

        if key == ord('q'):
            # 保存当前帧
            if state['labels']:
                all_labels[fidx] = [[int(x), int(y), str(n), str(t)]
                                    for x, y, n, t in state['labels']]
            save_all(save_path, all_labels)
            break

        elif key == ord(' '):
            state['paused'] = not state['paused']

        elif key == 2555904 or key == ord('n'):  # 右箭头 或 N = 下一帧
            if state['labels']:
                all_labels[fidx] = [[int(x), int(y), str(n), str(t)]
                                    for x, y, n, t in state['labels']]
            fidx = min(fidx + args.step, total - 1)

            if fidx in all_labels:
                state['labels'] = [[x, y, n, t] for x, y, n, t in all_labels[fidx]]
                state['is_manual'] = True
                cap.set(cv2.CAP_PROP_POS_FRAMES, fidx)
                _, frame = cap.read()
            else:
                labels, frame, table_info = auto_detect_frame(system, cap, fidx, table_info)
                state['labels'] = labels if labels else []
                state['is_manual'] = False
            state['selected'] = -1

        elif key == 2424832 or key == ord('p'):  # 左箭头 或 P = 上一帧
            if state['labels']:
                all_labels[fidx] = [[int(x), int(y), str(n), str(t)]
                                    for x, y, n, t in state['labels']]
            fidx = max(fidx - args.step, 0)

            if fidx in all_labels:
                state['labels'] = [[x, y, n, t] for x, y, n, t in all_labels[fidx]]
                state['is_manual'] = True
                cap.set(cv2.CAP_PROP_POS_FRAMES, fidx)
                _, frame = cap.read()
            else:
                labels, frame, table_info = auto_detect_frame(system, cap, fidx, table_info)
                state['labels'] = labels if labels else []
                state['is_manual'] = False
            state['selected'] = -1

        elif key == ord('s'):
            if state['labels']:
                all_labels[fidx] = [[int(x), int(y), str(n), str(t)]
                                    for x, y, n, t in state['labels']]
            save_all(save_path, all_labels)

        elif key == ord('r'):
            # 重置：重新自动识别
            labels, frame, table_info = auto_detect_frame(system, cap, fidx, table_info)
            state['labels'] = labels if labels else []
            state['is_manual'] = False
            state['selected'] = -1
            if fidx in all_labels:
                del all_labels[fidx]

        elif key in COLOR_TYPES:
            name, save_name, _, btype = COLOR_TYPES[key]
            sel = state['selected']
            if sel >= 0 and sel < len(state['labels']):
                state['labels'][sel][2] = name
                state['labels'][sel][3] = btype
                state['is_manual'] = True
            elif state['labels']:
                for i in range(len(state['labels']) - 1, -1, -1):
                    if state['labels'][i][2] == "NEW":
                        state['labels'][i][2] = name
                        state['labels'][i][3] = btype
                        state['is_manual'] = True
                        break

        # 播放模式
        if not state['paused']:
            if state['labels']:
                all_labels[fidx] = [[int(x), int(y), str(n), str(t)]
                                    for x, y, n, t in state['labels']]
            fidx = min(fidx + 1, total - 1)

            if fidx in all_labels:
                state['labels'] = [[x, y, n, t] for x, y, n, t in all_labels[fidx]]
                state['is_manual'] = True
                cap.set(cv2.CAP_PROP_POS_FRAMES, fidx)
                _, frame = cap.read()
            else:
                labels, frame, table_info = auto_detect_frame(system, cap, fidx, table_info)
                state['labels'] = labels if labels else []
                state['is_manual'] = False
            state['selected'] = -1

            if fidx >= total - 1:
                state['paused'] = True

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
