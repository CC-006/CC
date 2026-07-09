"""
台球手动标注工具
用法: python label_balls.py 视频路径 [--frame N]

操作说明:
  - 空格键: 暂停/播放
  - 左键点击球心: 标注该球
  - 右键点击已标注的球: 删除标注
  - 数字键 1-9: 选择当前标注球的颜色类型
  - R: 重置当前帧所有标注
  - N: 跳到下一帧
  - P: 跳到上一帧
  - S: 保存标注到文件
  - Q: 退出并保存

颜色类型:
  1=白球  2=黑八  3=红球  4=半红  5=黄球  6=半黄
  7=绿球  8=半绿  9=蓝球  0=半蓝  A=橙球  B=半橙
  C=粉球  D=半粉  E=棕球  F=半棕
"""

import cv2
import json
import os
import argparse
import numpy as np

COLOR_TYPES = {
    # 数字键 -> (显示名称, 保存名称, 颜色BGR, 类型)
    ord('1'): ("W", "白球(母球)", (255, 255, 255), "cue"),
    ord('2'): ("8", "黑八", (0, 0, 0), "black"),
    ord('3'): ("R", "红球", (0, 0, 255), "red"),
    ord('4'): ("HR", "半红", (0, 0, 255), "stripe"),
    ord('5'): ("Y", "黄球", (0, 215, 235), "solid"),
    ord('6'): ("HY", "半黄", (0, 215, 235), "stripe"),
    ord('7'): ("G", "绿球", (0, 128, 48), "solid"),
    ord('8'): ("HG", "半绿", (0, 128, 48), "stripe"),
    ord('9'): ("B", "蓝球", (192, 48, 48), "solid"),
    ord('0'): ("HB", "半蓝", (192, 48, 48), "stripe"),
    ord('a'): ("O", "橙球", (48, 128, 224), "solid"),
    ord('b'): ("HO", "半橙", (48, 128, 224), "stripe"),
    ord('c'): ("P", "粉球", (160, 128, 224), "solid"),
    ord('d'): ("HP", "半粉", (160, 128, 224), "stripe"),
    ord('e'): ("Br", "棕球", (19, 69, 139), "solid"),
    ord('f'): ("HBr", "半棕", (19, 69, 139), "stripe"),
}

SELECTED_COLORS = {}  # 全局: 当前选中的帧 -> [(x, y, "颜色名", "类型"), ...]
current_frame_idx = 0
current_labels = []  # 当前帧的标注列表
paused = True
frame = None
total_frames = 0
cap = None
save_path = None


def draw_ui(img, labels, frame_idx, paused_flag):
    """绘制标注界面"""
    h, w = img.shape[:2]
    vis = img.copy()

    # 半透明顶部面板
    overlay = vis.copy()
    cv2.rectangle(overlay, (0, 0), (w, 80), (40, 40, 40), -1)
    cv2.addWeighted(overlay, 0.6, vis, 0.4, 0, vis)

    # 帧信息
    cv2.putText(vis, f"Frame: {frame_idx}/{total_frames}",
                (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    cv2.putText(vis, f"[Space]播放/暂停 [N]下一帧 [P]上一帧 [S]保存 [Q]退出",
                (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1)
    pause_text = "|| 暂停" if paused_flag else "> 播放"
    cv2.putText(vis, pause_text, (10, 73), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                (0, 255, 0) if paused_flag else (0, 200, 255), 1)

    # 标注的球
    radius = 18
    for (x, y, name, btype) in labels:
        color = (0, 255, 0) if btype != "stripe" else (0, 200, 255)
        cv2.circle(vis, (x, y), radius, color, 2)
        cv2.circle(vis, (x, y), 3, color, -1)
        # 标签
        (tw, th), _ = cv2.getTextSize(name, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        cv2.rectangle(vis, (x - tw//2 - 4, y - radius - th - 8),
                      (x + tw//2 + 4, y - radius), (0, 0, 0), -1)
        cv2.putText(vis, name, (x - tw//2, y - radius - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)

    # 颜色选择面板
    panel_y = h - 120
    cv2.rectangle(overlay, (0, panel_y), (w, h), (40, 40, 40), -1)
    cv2.addWeighted(overlay, 0.7, vis, 0.3, 0, vis)
    cv2.putText(vis, "颜色: 1白 2黑 3红 4半红 5黄 6半黄 7绿 8半绿 9蓝 0半蓝 A橙 B半橙 C粉 D半粉 E棕 F半棕",
                (10, panel_y + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1)
    cv2.putText(vis, "[R]重置当前帧  [右键]删除球",
                (10, panel_y + 45), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1)
    cv2.putText(vis, f"已标注球数: {len(labels)}",
                (10, panel_y + 45 + 25), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 128), 1)

    return vis


def on_mouse(event, x, y, flags, param):
    """鼠标点击回调"""
    global current_labels
    if not paused:
        return
    radius = 18

    if event == cv2.EVENT_LBUTTONDOWN:
        # 检查是否点击了已有标注（点击圈内即选中）
        selected = None
        for i, (bx, by, bn, bt) in enumerate(current_labels):
            dist = np.sqrt((x - bx)**2 + (y - by)**2)
            if dist < radius:
                selected = (i, bn)
                break

        if selected:
            # 已有点击 → 显示当前颜色，等待键盘选择新颜色
            print(f"  [选中] {selected[1]} (位置 {current_labels[selected[0]][:2]})")
            print(f"  请按数字键选择新颜色，或按 Delete/Backspace 删除")
            cv2.setTrackbarPos("selected", "Ball Labeler", selected[0])
        else:
                        # 新球 → 添加到列表（默认"NEW"）
                        current_labels.append([x, y, "NEW", "solid"])
                        print(f"  [新增] 位置 ({x}, {y}) — 请按数字键选择颜色")

    elif event == cv2.EVENT_RBUTTONDOWN:
        # 右键删除最近的球
        for i, (bx, by, bn, bt) in enumerate(current_labels):
            dist = np.sqrt((x - bx)**2 + (y - by)**2)
            if dist < radius:
                removed = current_labels.pop(i)
                print(f"  [删除] {removed[2]} ({removed[0]}, {removed[1]})")
                break


def load_labels(json_path):
    """从JSON加载标注"""
    if os.path.exists(json_path):
        with open(json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        result = {}
        for k, v in data.items():
            result[int(k)] = v
        print(f"[加载] 已加载 {len(data)} 帧的标注数据")
        return result
    return {}


def save_labels(json_path):
    """保存标注到JSON"""
    # 先保存当前帧的标注
    if current_labels:
        SELECTED_COLORS[current_frame_idx] = [
            [x, y, name, btype] for (x, y, name, btype) in current_labels
        ]
    # 转为可序列化格式
    out = {}
    for fidx, labels in SELECTED_COLORS.items():
        out[str(fidx)] = [[int(x), int(y), str(name), str(btype)] for x, y, name, btype in labels]
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"[保存] 已保存 {len(out)} 帧的标注到: {json_path}")


def main():
    global current_frame_idx, current_labels, paused, frame, cap, total_frames, save_path, SELECTED_COLORS

    parser = argparse.ArgumentParser(description="台球手动标注工具")
    parser.add_argument("video", help="视频文件路径")
    parser.add_argument("--frame", type=int, default=0, help="起始帧 (默认: 0)")
    parser.add_argument("--labels", default=None, help="已有标注JSON文件路径")
    args = parser.parse_args()

    # 打开视频
    cap = cv2.VideoCapture(args.video)
    if not cap.isOpened():
        print(f"错误：无法打开视频 {args.video}")
        return

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    print(f"视频: {args.video}")
    print(f"总帧数: {total_frames}, FPS: {fps:.1f}")
    print(f"分辨率: {int(cap.get(3))}x{int(cap.get(4))}")

    # 加载已有标注
    labels_file = args.labels or args.video.replace('.mp4', '_labels.json').replace('.avi', '_labels.json')
    save_path = labels_file
    SELECTED_COLORS = load_labels(labels_file)

    # 跳到起始帧
    current_frame_idx = args.frame
    cap.set(cv2.CAP_PROP_POS_FRAMES, current_frame_idx)
    ret, frame = cap.read()
    if not ret:
        print("错误：无法读取起始帧")
        return

    # 加载当前帧的标注
    current_labels = SELECTED_COLORS.get(current_frame_idx, [])
    # 转换为可变列表
    current_labels = [[x, y, n, t] for x, y, n, t in current_labels] if current_labels else []

    # 窗口
    cv2.namedWindow("Ball Labeler")
    cv2.setMouseCallback("Ball Labeler", on_mouse)
    cv2.createTrackbar("selected", "Ball Labeler", -1, 50, lambda x: None)

    print("\n操作说明:")
    print("  [Space] 播放/暂停  [N/P] 上下帧  [S] 保存  [Q] 退出")
    print("  [左键] 标注球位置  [右键] 删除球  [R] 重置当前帧")
    print("  [1-H] 选择球的颜色类型")
    print(f"  当前帧: {current_frame_idx}")
    print("=" * 60)

    while True:
        vis = draw_ui(frame, current_labels, current_frame_idx, paused)
        cv2.imshow("Ball Labeler", vis)

        key = cv2.waitKeyEx(30)  # 支持上下箭头等扩展键

        if key == ord('q'):
            # 退出
            save_labels(save_path)
            break

        elif key == ord(' '):
            # 播放/暂停
            paused = not paused

        elif key == 2555904 or key == ord('n'):  # 右箭头 或 N = 下一帧
            # 下一帧
            if current_frame_idx < total_frames - 1:
                # 保存当前帧
                if current_labels:
                    SELECTED_COLORS[current_frame_idx] = [
                        [x, y, n, t] for (x, y, n, t) in current_labels
                    ]
                current_frame_idx += 1
                cap.set(cv2.CAP_PROP_POS_FRAMES, current_frame_idx)
                ret, frame = cap.read()
                if ret:
                    prev = SELECTED_COLORS.get(current_frame_idx, [])
                    current_labels = [[x, y, n, t] for x, y, n, t in prev] if prev else []
                print(f"  跳转: 帧 {current_frame_idx}")

        elif key == 2424832 or key == ord('p'):  # 左箭头 或 P = 上一帧
            # 上一帧
            if current_frame_idx > 0:
                if current_labels:
                    SELECTED_COLORS[current_frame_idx] = [
                        [x, y, n, t] for (x, y, n, t) in current_labels
                    ]
                current_frame_idx -= 1
                cap.set(cv2.CAP_PROP_POS_FRAMES, current_frame_idx)
                ret, frame = cap.read()
                if ret:
                    prev = SELECTED_COLORS.get(current_frame_idx, [])
                    current_labels = [[x, y, n, t] for x, y, n, t in prev] if prev else []
                print(f"  跳转: 帧 {current_frame_idx}")

        elif key == ord('s'):
            # 保存
            save_labels(save_path)

        elif key == ord('r'):
            # 重置当前帧
            current_labels = []
            SELECTED_COLORS.pop(current_frame_idx, None)
            print(f"  [重置] 帧 {current_frame_idx} 标注已清除")

        elif key in COLOR_TYPES:
            # 颜色选择
            name, save_name, rgb, btype = COLOR_TYPES[key]
            # 如果有选中的球（从trackbar获取），修改它
            sel_idx = cv2.getTrackbarPos("selected", "Ball Labeler")
            if sel_idx >= 0 and sel_idx < len(current_labels):
                current_labels[sel_idx][2] = name
                current_labels[sel_idx][3] = btype
                cv2.setTrackbarPos("selected", "Ball Labeler", -1)
                print(f"  [修改] 球#{sel_idx} → {name} ({btype})")
            elif current_labels:
                # 修改最后一个未标注的球
                found = False
                for i in range(len(current_labels) - 1, -1, -1):
                    if current_labels[i][2] == "NEW":
                        current_labels[i][2] = name
                        current_labels[i][3] = btype
                        print(f"  [标注] 球#{i} → {name} ({btype})")
                        found = True
                        break
                if not found:
                    print(f"  [提示] 没有待标注的球，请先点击球心位置添加")

        elif key == 8 or key == 127:  # Backspace / Delete
            sel_idx = cv2.getTrackbarPos("selected", "Ball Labeler")
            if sel_idx >= 0 and sel_idx < len(current_labels):
                removed = current_labels.pop(sel_idx)
                cv2.setTrackbarPos("selected", "Ball Labeler", -1)
                print(f"  [删除] {removed[2]} (球#{sel_idx})")

        # 播放模式
        if not paused:
            ret, frame = cap.read()
            if ret:
                current_frame_idx += 1
                prev = SELECTED_COLORS.get(current_frame_idx, [])
                current_labels = [[x, y, n, t] for x, y, n, t in prev] if prev else []
            else:
                paused = True
                print("视频结束")

    cap.release()
    cv2.destroyAllWindows()
    print(f"\n标注已保存到: {save_path}")
    print(f"共标注 {len(SELECTED_COLORS)} 帧")


if __name__ == "__main__":
    main()
