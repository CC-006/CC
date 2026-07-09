"""
标注对比验证工具
对比手动标注与系统识别结果，计算准确率并可视化
用法: python verify_labels.py 视频路径 --labels 标注JSON路径 [--yolo]
"""

import cv2
import json
import sys
import os
import argparse
import numpy as np
from collections import defaultdict

COLOR_DISPLAY = {
    "W": "1白", "8": "2黑", "R": "3红", "HR": "4半红",
    "Y": "5黄", "HY": "6半黄", "G": "7绿", "HG": "8半绿",
    "B": "9蓝", "HB": "0半蓝", "O": "A橙", "HO": "B半橙",
    "P": "C粉", "HP": "D半粉", "Br": "E棕", "HBr": "F半棕",
    "NEW": "??"
}


def load_labels(json_path):
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return {int(k): v for k, v in data.items()}


def run_detection(video_path, frame_indices, use_yolo, game_type="chinese_eight"):
    """对指定帧运行识别，返回 {frame_idx: [balls]}"""
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "billiard_system"))
    from billiard_system import BilliardRecognitionSystem

    system = BilliardRecognitionSystem(video_path, output_dir="output",
                                        game_type=game_type, init_frames=1,
                                        tracking_mode=False, use_yolo=use_yolo)
    cap = cv2.VideoCapture(video_path)

    results = {}
    for fidx in sorted(frame_indices):
        cap.set(cv2.CAP_PROP_POS_FRAMES, fidx)
        ret, frame_in = cap.read()
        if not ret:
            break

        # 桌面检测（首帧）
        if fidx == min(frame_indices):
            table_info = system.table_detector.detect(frame_in)
            pockets = system.pocket_detector.detect(frame_in, table_info)
            table_info.pockets = pockets
        else:
            table_info = system.locked_table_info if hasattr(system, 'locked_table_info') else table_info
            if table_info is None:
                table_info = system.table_detector.detect(frame_in)
                pockets = system.pocket_detector.detect(frame_in, table_info)
                table_info.pockets = pockets

        # 球检测
        balls = system.ball_detector.detect(frame_in, table_info)
        results[fidx] = []
        for b in balls:
            results[fidx].append({
                "x": int(b.x), "y": int(b.y), "name": b.color_name,
                "type": b.ball_type, "conf": round(b.confidence, 2)
            })

    cap.release()
    return results


def match_balls(manual_balls, detected_balls, max_dist=40):
    """贪心匹配手动标注球和检测球，返回 (匹配对, 未匹配手动, 未匹配检测)"""
    matched = []
    used_m = set()
    used_d = set()

    # 计算距离对
    pairs = []
    for mi, (mx, my, mn, mt) in enumerate(manual_balls):
        for di, db in enumerate(detected_balls):
            dist = np.sqrt((mx - db['x'])**2 + (my - db['y'])**2)
            if dist < max_dist:
                pairs.append((dist, mi, di))

    pairs.sort(key=lambda x: x[0])
    for dist, mi, di in pairs:
        if mi in used_m or di in used_d:
            continue
        used_m.add(mi)
        used_d.add(di)
        m = manual_balls[mi]
        d = detected_balls[di]
        matched.append((m, d))

    unmatched_m = [manual_balls[i] for i in range(len(manual_balls)) if i not in used_m]
    unmatched_d = [detected_balls[i] for i in range(len(detected_balls)) if i not in used_d]
    return matched, unmatched_m, unmatched_d


def name_to_abbr(detected_name):
    """将系统识别名称转为缩写"""
    mapping = {
        "白球(母球)": "W", "黑八": "8", "红球": "R", "半红": "HR",
        "黄球": "Y", "半黄": "HY", "绿球": "G", "半绿": "HG",
        "蓝球": "B", "半蓝": "HB", "橙球": "O", "半橙": "HO",
        "粉球": "P", "半粉": "HP", "棕球": "Br", "半棕": "HBr",
        "紫球": "Pu", "半紫": "HPu",
        "花色球": "??", "全色球": "??", "待识别": "??",
    }
    return mapping.get(detected_name, detected_name[:3])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("video", help="视频路径")
    parser.add_argument("--labels", required=True, help="手动标注JSON路径")
    parser.add_argument("--yolo", action="store_true", help="启用YOLO")
    parser.add_argument("--frames", help="指定帧号(逗号分隔, 如0,50,100)，默认全部标注帧")
    args = parser.parse_args()

    # 加载手动标注
    manual = load_labels(args.labels)
    if args.frames:
        frame_list = [int(f) for f in args.frames.split(",")]
    else:
        frame_list = sorted(manual.keys())

    print(f"\n{'='*60}")
    print(f"标注对比分析")
    print(f"手动标注: {args.labels} ({len(manual)} 帧)")
    print(f"待检测帧: {len(frame_list)} 帧")
    print(f"{'='*60}\n")

    # 运行识别
    print("正在运行识别系统...")
    detected = run_detection(args.video, frame_list, args.yolo)
    print(f"识别完成: {len(detected)} 帧\n")

    # 逐帧对比
    total_m = 0  # 手动标注总数
    total_d = 0  # 检测总数
    total_correct = 0  # 颜色匹配正确数
    total_wrong = 0  # 颜色匹配错误数
    total_missed = 0  # 手动标注没检测到的
    total_extra = 0  # 检测到但手动没标注的

    for fidx in sorted(frame_list):
        m_balls = manual.get(fidx, [])
        d_balls = detected.get(fidx, [])

        if not m_balls:
            continue

        matched, unmatched_m, unmatched_d = match_balls(m_balls, d_balls)

        frame_correct = 0
        frame_wrong = 0
        wrong_details = []

        for (mx, my, mn, mt), db in matched:
            d_abbr = name_to_abbr(db['name'])
            if d_abbr == mn and db['type'] == mt:
                frame_correct += 1
            else:
                frame_wrong += 1
                wrong_details.append(f"  位置({mx},{my}): 标注={COLOR_DISPLAY.get(mn,mn)}/{mt}, 检测={db['name']}/{db['type']}")

        total_m += len(m_balls)
        total_d += len(d_balls)
        total_correct += frame_correct
        total_wrong += frame_wrong
        total_missed += len(unmatched_m)
        total_extra += len(unmatched_d)

        acc = frame_correct / max(len(m_balls), 1) * 100
        bar = "#" * int(acc // 5) + "-" * (20 - int(acc // 5))
        print(f"帧 {fidx:4d}: {len(m_balls)}球 正确{frame_correct} 错误{frame_wrong} "
              f"漏检{len(unmatched_m)} 多检{len(unmatched_d)} | [{bar}] {acc:.0f}%")
        for w in wrong_details:
            print(w)

    # 汇总
    print(f"\n{'='*60}")
    print(f"汇总统计")
    print(f"{'='*60}")
    print(f"分析帧数:     {len(frame_list)}")
    print(f"手动标注球:   {total_m}")
    print(f"系统检测球:   {total_d}")
    print(f"颜色正确:     {total_correct}")
    print(f"颜色错误:     {total_wrong}")
    print(f"漏检(有标注未检测到): {total_missed}")
    print(f"多检(检测到未标注):   {total_extra}")
    if total_m > 0:
        print(f"颜色准确率:   {total_correct/total_m*100:.1f}%")
        print(f"检测召回率:   {(total_correct+total_wrong)/total_m*100:.1f}%")
    print(f"{'='*60}")

    # 按颜色统计错误
    if total_wrong > 0:
        print(f"\n--- 颜色误判详情 ---")
        confusion = defaultdict(lambda: defaultdict(int))
        for fidx in sorted(frame_list):
            m_balls = manual.get(fidx, [])
            d_balls = detected.get(fidx, [])
            matched, _, _ = match_balls(m_balls, d_balls)
            for (mx, my, mn, mt), db in matched:
                d_abbr = name_to_abbr(db['name'])
                if d_abbr != mn or db['type'] != mt:
                    confusion[f"{mn}/{mt}"][f"{db['name']}/{db['type']}"] += 1
        for manual_label, wrongs in sorted(confusion.items()):
            for detected_label, count in sorted(wrongs.items(), key=lambda x: -x[1]):
                print(f"  标注={manual_label} → 检测={detected_label} ({count}次)")


if __name__ == "__main__":
    main()
