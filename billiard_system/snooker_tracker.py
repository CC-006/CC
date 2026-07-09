"""
斯诺克专用追踪系统 —— 初始帧精细识别 + 逐帧追踪 + 规则引擎
============================================================
核心思路：
 1. 初始帧（静止画面）：精细识别所有球，给15个红球编号 R1~R15
 2. 后续帧：匈牙利匹配 + 卡尔曼滤波追踪
 3. 规则引擎：实时判定交替击球、得分、犯规、比赛阶段

优势：
 - 红球可以区分（初始位置编号，之后靠追踪维持身份）
 - 速度更快（追踪比颜色识别快 10~50 倍）
 - 稳定性更高（匈牙利匹配比纯光流更鲁棒）
 - 完整的斯诺克规则引擎（交替击球、得分、犯规判定）

用法：
  python snooker_tracker.py 斯诺克.mp4 -o output --init-frame 0
"""

import cv2
import numpy as np
import json
import os
import sys
import time
from pathlib import Path
from collections import defaultdict, deque
from dataclasses import dataclass, field, asdict
from typing import List, Tuple, Optional, Dict, Any, Set
from enum import Enum, auto


def _numpy_json_default(obj):
    """JSON encoder default handler for numpy types."""
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


# 导入原有系统的模块
sys.path.insert(0, str(Path(__file__).parent))
from billiard_system import (
    Ball, Pocket, TableInfo, FrameResult, SessionResult, GameType,
    TableDetector, PocketDetector, BallDetector, Visualizer,
    SNOOKER_COLORS
)

# 尝试导入 scipy 用于匈牙利算法
try:
    from scipy.optimize import linear_sum_assignment
    HAS_SCIPY = True
except ImportError:
    HAS_SCIPY = False

# ============================================================
# 增强版 Ball 数据模型（带斯诺克编号）
# ============================================================

@dataclass
class SnookerBall:
    """斯诺克追踪球的数据"""
    id: int                    # 追踪 ID
    x: float                   # 当前 x 坐标
    y: float                   # 当前 y 坐标
    radius: float              # 半径
    color_name: str            # 颜色名称
    color_hex: str             # 十六进制颜色
    ball_type: str             # "cue" | "red" | "color"
    red_number: int = 0        # 红球编号 R1~R15（0 表示非红球）
    snooker_label: str = ""    # 斯诺克标签，如 "母球" "R1" "黄(2分)" "绿(3分)" ...
    score_value: int = 0       # 分值（母球0 红球1 黄2 绿3 棕4 蓝5 粉6 黑7）
    confidence: float = 1.0    # 追踪置信度
    is_active: bool = True     # 是否在桌面上（False=已进袋）
    pocketed_frame: int = -1   # 进袋帧号
    track_history: List[Tuple[float, float]] = field(default_factory=list)  # 轨迹历史

    def to_ball(self) -> Ball:
        """转换为原有 Ball 格式（兼容现有系统）"""
        return Ball(
            ball_id=self.id,
            x=self.x, y=self.y, radius=self.radius,
            color_name=self.color_name, color_hex=self.color_hex,
            ball_type=self.ball_type, confidence=self.confidence
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "x": round(self.x, 1), "y": round(self.y, 1),
            "radius": round(self.radius, 1),
            "color_name": self.color_name, "color_hex": self.color_hex,
            "ball_type": self.ball_type,
            "red_number": self.red_number,
            "snooker_label": self.snooker_label,
            "score_value": self.score_value,
            "confidence": round(self.confidence, 3),
            "is_active": self.is_active,
            "pocketed_frame": self.pocketed_frame,
        }


# ============================================================
# 斯诺克初始化器 —— 初始帧精细识别 + 红球编号
# ============================================================

class SnookerInitializer:
    """
    在初始静止帧中精细识别所有球，并给红球编号。
    
    策略：
    1. 多次迭代 HSV 检测（更宽松的参数，确保不遗漏）
    2. 颜色确认（对每个候选做精细颜色采样）
    3. 红球按位置排序编号（从上到下、从左到右）
    4. 彩球按颜色确认身份
    """

    def __init__(self):
        self.ball_detector = BallDetector(game_type="snooker")
        # ★ 初始红球锚点：{red_number(1~15): (x, y, radius)}
        # 用于后续帧红球编号匹配，保持编号一致性
        self._red_anchor_positions: Dict[int, Tuple[float, float, float]] = {}

    def initialize(self, frame: np.ndarray, table_info: TableInfo,
                   pockets: List[Pocket]) -> List[SnookerBall]:
        """
        初始帧精细识别所有球（多次迭代 + 彩球专项搜索）
        
        返回：已编号的 SnookerBall 列表
        """
        print("\n  [初始化] 开始初始帧精细识别...")

        # 第一步：用现有检测器做完整检测
        raw_balls = self.ball_detector.detect(frame, table_info)
        print(f"  [初始化] 第一轮检测到 {len(raw_balls)} 个候选球")

        # 第二步：分析是否缺少必需彩球
        detected_colors = set()
        for b in raw_balls:
            if "黄" in (b.color_name or ""): detected_colors.add("yellow")
            if "绿" in (b.color_name or ""): detected_colors.add("green")
            if "棕" in (b.color_name or ""): detected_colors.add("brown")
            if "蓝" in (b.color_name or ""): detected_colors.add("blue")
            if "粉" in (b.color_name or ""): detected_colors.add("pink")
            if "黑" in (b.color_name or ""): detected_colors.add("black")
            if "白" in (b.color_name or "") or b.ball_type == "cue": detected_colors.add("cue")

        required_colors = {"yellow", "green", "brown", "blue", "pink", "black", "cue"}
        missing_colors = required_colors - detected_colors

        if missing_colors:
            print(f"  [初始化] 缺少彩球: {missing_colors}，启动专项搜索...")
            extra_balls = self._search_missing_colors(frame, table_info, pockets, missing_colors)
            print(f"  [初始化] 专项搜索找到 {len(extra_balls)} 个遗漏球")
            raw_balls.extend(extra_balls)

        # 如果第一轮检测到球太少（< 15颗），启动全局 HoughCircles 兜底搜索
        # 这会补充 BallDetector 漏检的红球和彩球
        if len(raw_balls) < 15:
            print(f"  [初始化] 检测球数({len(raw_balls)})不足，启动全局兜底搜索...")
            extra_all = self._search_all_balls(frame, table_info, pockets, raw_balls)
            print(f"  [初始化] 兜底搜索找到 {len(extra_all)} 个遗漏球")
            raw_balls.extend(extra_all)

        print(f"  [初始化] 共检测到 {len(raw_balls)} 个候选球")

        # 第二步：分类球
        red_balls = []    # 红球候选
        cue_ball = None   # 母球
        color_balls = []  # 彩球（黄绿棕蓝粉黑）

        for b in raw_balls:
            if b.ball_type == "cue":
                # 母球候选：用 _guess_snooker_ball 二次验证
                verified = self._guess_snooker_ball(frame, b)
                if verified == "cue":
                    # 确认是母球
                    if cue_ball is None or b.confidence > cue_ball.confidence:
                        if cue_ball is not None:
                            cue_ball.ball_type = "red"
                            cue_ball.color_name = "红球"
                            red_balls.append(cue_ball)
                        cue_ball = b
                elif verified == "red":
                    # 检测器误判，实际是红球
                    b.ball_type = "red"
                    b.color_name = "红球"
                    red_balls.append(b)
                elif verified in ("yellow", "green", "brown", "blue", "pink", "black"):
                    b.ball_type = "color"
                    b.color_name = self._snooker_color_name(verified)
                    color_balls.append(b)
                else:
                    # 无法确定，用评分判断
                    cue_score = self._score_as_cue(frame, int(b.x), int(b.y), int(b.radius))
                    if cue_score > 0.45:
                        if cue_ball is None or b.confidence > cue_ball.confidence:
                            if cue_ball is not None:
                                cue_ball.ball_type = "red"
                                cue_ball.color_name = "红球"
                                red_balls.append(cue_ball)
                            cue_ball = b
                    else:
                        # 不是母球，归入红球候选
                        b.ball_type = "red"
                        b.color_name = "红球"
                        red_balls.append(b)
            elif b.ball_type == "red":
                red_balls.append(b)
            elif b.ball_type in ("color", "solid"):
                # solid 类型的在斯诺克中可能是彩球
                b.ball_type = "color"
                color_balls.append(b)
            elif b.ball_type == "black":
                b.ball_type = "color"
                color_balls.append(b)
            else:
                # 未识别 → 尝试精细颜色判断
                refined = self._guess_snooker_ball(frame, b)
                if refined == "red":
                    b.ball_type = "red"
                    b.color_name = "红球"
                    red_balls.append(b)
                elif refined == "cue":
                    if cue_ball is None:
                        cue_ball = b
                    else:
                        # 已有母球，可能是红球被误判
                        b.ball_type = "red"
                        b.color_name = "红球"
                        red_balls.append(b)
                elif refined in ("yellow", "green", "brown", "blue", "pink", "black"):
                    b.ball_type = "color"
                    b.color_name = self._snooker_color_name(refined)
                    color_balls.append(b)
                else:
                    # 无法确定 → 先归为红球候选
                    red_balls.append(b)

        # 第三步：红球候选二次验证（防止白球/棕球混入红球列表）
        verified_reds = []
        for rb in red_balls:
            actual = self._guess_snooker_ball(frame, rb)
            if actual == "cue":
                # 被误判为红球的白球
                if cue_ball is None:
                    rb.ball_type = "cue"
                    rb.color_name = "白球(母球)"
                    rb.color_hex = "#FFFFFF"
                    cue_ball = rb
                else:
                    # 已有母球，这个可能确实是红球但颜色偏白
                    rb.ball_type = "red"
                    rb.color_name = "红球"
                    rb.color_hex = "#E03030"
                    verified_reds.append(rb)
            elif actual == "brown":
                # 棕球被误判为红球 → 加入彩球候选
                rb.ball_type = "color"
                rb.color_name = self._snooker_color_name("brown")
                color_balls.append(rb)
            elif actual in ("yellow", "green", "blue", "pink", "black"):
                rb.ball_type = "color"
                rb.color_name = self._snooker_color_name(actual)
                color_balls.append(rb)
            elif actual == "red":
                rb.ball_type = "red"
                rb.color_name = "红球"
                rb.color_hex = "#E03030"
                verified_reds.append(rb)
            else:
                # 无法确定，保留为红球候选
                verified_reds.append(rb)
        red_balls = verified_reds

        # 第四步：彩球去重（每种颜色只能有 1 颗）
        color_balls = self._deduplicate_colors(color_balls, frame)

        # 第五步：确保有母球
        if cue_ball is None:
            # 从检测结果中找最像白球的（用 _guess_snooker_ball 验证）
            white_like = [b for b in raw_balls if "白" in (b.color_name or "")]
            if white_like:
                cue_ball = white_like[0]
                cue_ball.ball_type = "cue"
                cue_ball.color_name = "白球(母球)"
                cue_ball.color_hex = "#FFFFFF"
            else:
                # 用 BGR 均衡度 + 亮度综合评分来找母球，而非简单选最亮
                if raw_balls:
                    best_cue_score = -1
                    best_cue_candidate = None
                    for b in raw_balls:
                        # 排除已经明确归类为彩球或红球的
                        if b.ball_type in ("color", "red"):
                            # 但仍用 _guess_snooker_ball 二次确认
                            guessed = self._guess_snooker_ball(frame, b)
                            if guessed == "cue":
                                b.ball_type = "cue"
                                b.color_name = "白球(母球)"
                                b.color_hex = "#FFFFFF"
                                cue_ball = b
                                best_cue_candidate = None
                                break
                            continue

                        score = self._score_as_cue(frame, int(b.x), int(b.y), int(b.radius))
                        if score > best_cue_score:
                            best_cue_score = score
                            best_cue_candidate = b

                    if best_cue_candidate and best_cue_score > 0.4:
                        cue_ball = best_cue_candidate
                        cue_ball.ball_type = "cue"
                        cue_ball.color_name = "白球(母球)"
                        cue_ball.color_hex = "#FFFFFF"
                    elif best_cue_candidate:
                        # 阈值不够，不强行赋值，宁可少母球也不错判
                        print(f"  [警告] 未找到置信母球候选 (最高评分: {best_cue_score:.2f})")

        # 第六步：红球去重 + 编号
        red_balls = self._deduplicate_reds(red_balls)
        red_balls = self._number_red_balls(red_balls)

        # 6.5步：全局去重（所有类型球之间，避免不同检测源产生重叠）
        # 将母球、红球、彩球按置信度排序，去重后重新分类
        all_candidates = []
        if cue_ball:
            all_candidates.append(("cue", cue_ball))
        for rb in red_balls:
            all_candidates.append(("red", rb))
        for cb in color_balls:
            all_candidates.append(("color", cb))

        # 按置信度降序排列
        all_candidates.sort(key=lambda x: x[1].confidence, reverse=True)

        # 全局去重
        final_cue = None
        final_reds = []
        final_colors = []
        used_positions = []  # [(x, y, radius), ...]

        for btype, b in all_candidates:
            # 检查与已保留球的距离
            overlap = False
            for ux, uy, ur in used_positions:
                dist = np.sqrt((b.x - ux)**2 + (b.y - uy)**2)
                if dist < (b.radius + ur) * 0.55:  # ★ 进一步收紧到 55% 半径和
                    overlap = True
                    break
            if overlap:
                continue

            used_positions.append((b.x, b.y, b.radius))

            if btype == "cue":
                if final_cue is None:
                    final_cue = b
                else:
                    # 已经有一个母球，这个归为红球
                    b.ball_type = "red"
                    b.color_name = "红球"
                    b.color_hex = "#E03030"
                    final_reds.append(b)
            elif btype == "red":
                final_reds.append(b)
            elif btype == "color":
                final_colors.append(b)

        cue_ball = final_cue
        red_balls = final_reds
        color_balls = final_colors

        if red_balls:
            red_balls = self._number_red_balls(red_balls)

        # 第七步：构建最终球列表
        all_balls = []

        # 母球（id=0）
        if cue_ball:
            all_balls.append(SnookerBall(
                id=0, x=cue_ball.x, y=cue_ball.y, radius=cue_ball.radius,
                color_name="白球(母球)", color_hex="#FFFFFF",
                ball_type="cue", red_number=0, snooker_label="母球",
                score_value=0, confidence=1.0, is_active=True,
                track_history=[(cue_ball.x, cue_ball.y)]
            ))

        # 红球 R1~R15
        for i, rb in enumerate(red_balls):
            all_balls.append(SnookerBall(
                id=i + 1, x=rb.x, y=rb.y, radius=rb.radius,
                color_name="红球", color_hex="#E03030",
                ball_type="red", red_number=i + 1,
                snooker_label=f"R{i + 1}", score_value=1,
                confidence=1.0, is_active=True,
                track_history=[(rb.x, rb.y)]
            ))

        # 彩球
        score_map = {"黄": 2, "绿": 3, "棕": 4, "蓝": 5, "粉": 6, "黑": 7}
        # 彩球 id 从 16 开始（红球 id 1~15，母球 id 0），避免冲突
        next_id = 16
        for cb in color_balls:
            short_name = self._get_color_short(cb.color_name)
            score = score_map.get(short_name, 0)
            all_balls.append(SnookerBall(
                id=next_id, x=cb.x, y=cb.y, radius=cb.radius,
                color_name=cb.color_name, color_hex=cb.color_hex,
                ball_type="color", red_number=0,
                snooker_label=f"{short_name}({score}分)" if score else short_name,
                score_value=score, confidence=1.0, is_active=True,
                track_history=[(cb.x, cb.y)]
            ))
            next_id += 1

        print(f"  [初始化] 完成! 共 {len(all_balls)} 颗球:")
        for b in all_balls:
            print(f"    {b.snooker_label}: ({b.x:.0f}, {b.y:.0f}) r={b.radius:.0f}")

        # ★ 保存红球锚点（初始帧中 R1~R15 的位置），用于后续帧编号匹配
        self._red_anchor_positions = {}
        for b in all_balls:
            if b.ball_type == "red" and b.red_number > 0:
                self._red_anchor_positions[b.red_number] = (b.x, b.y, b.radius)

        return all_balls

    def realtime_detect(self, frame: np.ndarray, table_info: TableInfo,
                        pockets: List[Pocket]) -> List[SnookerBall]:
        """
        轻量级实时识别（每帧调用，替代 initialize 的重检测流程）
        
        与 initialize 的区别：
        1. 不做 print 日志输出（I/O 阻塞）
        2. 不做 _search_missing_colors 专项搜索（太慢）
        3. 不做 _search_all_balls 兜底 HoughCircles（太慢）
        4. 不做红球编号（红球位置会变，编号无意义）
        5. 不做 table_mask 严格过滤（避免内缩 12% 切掉边缘红球）
        """
        # ★ 使用 ball_detector.detect() 获取完整检测结果（含光照自适应）
        # 但 detect() 内部的 table_mask 内缩12%会切掉边缘红球，所以后续再用无mask检测补充
        raw_balls = self.ball_detector.detect(frame, table_info)

        # 如果检测结果太少，启动多级补充检测
        if len(raw_balls) < 18:
            # 第一级：无 table_mask 限制的宽松 HSV 检测
            extra = self._quick_detect_all(frame, table_info, pockets)
            existing_positions = set()
            for b in raw_balls:
                existing_positions.add((int(b.x), int(b.y)))
            for cx, cy, cr, cn, ch, bt in extra:
                # 检查是否与已有球重叠
                overlap = any(
                    np.sqrt((cx - bx)**2 + (cy - by)**2) < (cr + br) * 0.5
                    for bx, by, br in [(b.x, b.y, b.radius) for b in raw_balls]
                )
                if not overlap:
                    raw_balls.append(Ball(ball_id=-1, x=cx, y=cy, radius=cr,
                                          color_name=cn, color_hex=ch, ball_type=bt, confidence=0.7))
        
        # 第二级：如果仍然太少（<15），启动 HoughCircles 兜底检测
        if len(raw_balls) < 15:
            hough_extra = self._search_all_balls(frame, table_info, pockets, raw_balls)
            if hough_extra:
                for cx, cy, cr, cn, ch, bt in hough_extra:
                    overlap = any(
                        np.sqrt((cx - b.x)**2 + (cy - b.y)**2) < (cr + b.radius) * 0.5
                        for b in raw_balls
                    )
                    if not overlap:
                        raw_balls.append(Ball(ball_id=-1, x=cx, y=cy, radius=cr,
                                              color_name=cn, color_hex=ch, ball_type=bt, confidence=0.65))

        # --- BGR 二次验证 + 分类（复用 initialize 中的分类逻辑，但精简） ---
        reds, cue_ball, colors = self._classify_raw_balls(frame, raw_balls)

        # --- 彩球去重（每种颜色只能有 1 颗）---
        colors = self._deduplicate_colors(colors, frame)

        # --- 红球去重 ---
        reds = self._deduplicate_reds(reds)

        # --- 确保有母球 ---
        if cue_ball is None:
            white_like = [b for b in raw_balls if "白" in (b.color_name or "")]
            if white_like:
                cue_ball = white_like[0]
                cue_ball.ball_type = "cue"
                cue_ball.color_name = "白球(母球)"
                cue_ball.color_hex = "#FFFFFF"
            else:
                best_cue_score = -1
                best_cue_candidate = None
                for b in raw_balls:
                    if b.ball_type in ("color",):
                        continue
                    score = self._score_as_cue(frame, int(b.x), int(b.y), int(b.radius))
                    if score > best_cue_score:
                        best_cue_score = score
                        best_cue_candidate = b
                if best_cue_candidate is not None and best_cue_score > 0.40:
                    best_cue_candidate.ball_type = "cue"
                    best_cue_candidate.color_name = "白球(母球)"
                    best_cue_candidate.color_hex = "#FFFFFF"
                    cue_ball = best_cue_candidate

        # --- 全局去重 ---
        all_candidates = []
        if cue_ball:
            all_candidates.append(("cue", cue_ball))
        for rb in reds:
            all_candidates.append(("red", rb))
        for cb in colors:
            all_candidates.append(("color", cb))
        all_candidates.sort(key=lambda x: x[1].confidence, reverse=True)

        final_cue, final_reds, final_colors = None, [], []
        used_positions = []
        for btype, b in all_candidates:
            overlap = any(
                np.sqrt((b.x - ux)**2 + (b.y - uy)**2) < (b.radius + ur) * 0.55
                for ux, uy, ur in used_positions
            )
            if overlap:
                continue
            used_positions.append((b.x, b.y, b.radius))
            if btype == "cue":
                if final_cue is None:
                    final_cue = b
                else:
                    b.ball_type = "red"; b.color_name = "红球"; b.color_hex = "#E03030"
                    final_reds.append(b)
            elif btype == "red":
                final_reds.append(b)
            else:
                final_colors.append(b)

        # --- 构建结果 ---
        all_balls = []
        if final_cue:
            all_balls.append(SnookerBall(
                id=0, x=final_cue.x, y=final_cue.y, radius=final_cue.radius,
                color_name="白球(母球)", color_hex="#FFFFFF",
                ball_type="cue", red_number=0, snooker_label="母球",
                score_value=0, confidence=1.0, is_active=True,
                track_history=[(final_cue.x, final_cue.y)]
            ))

        # ★ 红球编号：用初始锚点做距离匹配，保持编号一致性
        red_number_map = self._match_red_to_anchors(final_reds)
        for rb in final_reds:
            rn = red_number_map.get(id(rb), 0)
            if rn == 0:
                # 未匹配到锚点，用位置排序兜底（不会出现但保留）
                rn = len([b for b in all_balls if b.ball_type == "red"]) + 1
            all_balls.append(SnookerBall(
                id=rn, x=rb.x, y=rb.y, radius=rb.radius,
                color_name="红球", color_hex="#E03030",
                ball_type="red", red_number=rn,
                snooker_label=f"R{rn}", score_value=1,
                confidence=1.0, is_active=True,
                track_history=[(rb.x, rb.y)]
            ))
        score_map = {"黄": 2, "绿": 3, "棕": 4, "蓝": 5, "粉": 6, "黑": 7}
        # 彩球 id 从 16 开始（红球 id 1~15，母球 id 0），避免冲突
        next_id = 16
        for cb in final_colors:
            short_name = self._get_color_short(cb.color_name)
            score = next((v for k, v in score_map.items() if k in (cb.color_name or "")), 0)
            all_balls.append(SnookerBall(
                id=next_id, x=cb.x, y=cb.y, radius=cb.radius,
                color_name=cb.color_name, color_hex=cb.color_hex,
                ball_type="color", red_number=0,
                snooker_label=f"{short_name}({score}分)" if score else short_name,
                score_value=score, confidence=1.0, is_active=True,
                track_history=[(cb.x, cb.y)]
            ))
            next_id += 1

        return all_balls

    def _classify_raw_balls(self, frame: np.ndarray, raw_balls: List[Ball]
                            ) -> Tuple[List[Ball], Optional[Ball], List[Ball]]:
        """
        对 ball_detector.detect() 的原始结果做 BGR 二次验证分类
        （与 initialize 中第二步逻辑相同，但精简：不做 _score_as_cue 二次尝试）
        """
        reds, cue_ball, colors = [], None, []
        for b in raw_balls:
            if b.ball_type == "cue":
                verified = self._guess_snooker_ball(frame, b)
                if verified == "cue":
                    if cue_ball is None or b.confidence > cue_ball.confidence:
                        if cue_ball is not None:
                            cue_ball.ball_type = "red"; cue_ball.color_name = "红球"
                            reds.append(cue_ball)
                        cue_ball = b
                elif verified == "red":
                    b.ball_type = "red"; b.color_name = "红球"; reds.append(b)
                elif verified in ("yellow", "green", "brown", "blue", "pink", "black"):
                    b.ball_type = "color"; b.color_name = self._snooker_color_name(verified)
                    colors.append(b)
                else:
                    reds.append(b)
            elif b.ball_type == "red":
                reds.append(b)
            elif b.ball_type in ("color", "solid", "black"):
                b.ball_type = "color"
                colors.append(b)
            else:
                refined = self._guess_snooker_ball(frame, b)
                if refined == "red":
                    b.ball_type = "red"; b.color_name = "红球"; reds.append(b)
                elif refined == "cue":
                    if cue_ball is None:
                        cue_ball = b
                    else:
                        b.ball_type = "red"; b.color_name = "红球"; reds.append(b)
                elif refined in ("yellow", "green", "brown", "blue", "pink", "black"):
                    b.ball_type = "color"; b.color_name = self._snooker_color_name(refined)
                    colors.append(b)
                else:
                    reds.append(b)
        return reds, cue_ball, colors

    def _quick_detect_all(self, frame: np.ndarray, table_info: TableInfo,
                          pockets: List[Pocket]) -> List[Tuple[float, float, float, str, str, str]]:
        """快速检测所有球（基于 HSV 颜色分割，不做 table_mask 限制以覆盖桌面边缘区域）"""
        h_orig, w_orig = frame.shape[:2]
        scale = 1.0
        if max(h_orig, w_orig) > 960:
            scale = 960.0 / max(h_orig, w_orig)
            new_w = int(w_orig * scale)
            new_h = int(h_orig * scale)
            small_frame = cv2.resize(frame, (new_w, new_h))
        else:
            small_frame = frame.copy()

        enhanced = self.ball_detector._preprocess_frame(small_frame)
        hsv = cv2.cvtColor(enhanced, cv2.COLOR_BGR2HSV)
        # ★ 光照自适应调整（与 ball_detector.detect() 一致）
        self.ball_detector._adjust_thresholds_for_lighting(hsv, None)

        # ★ 使用轻度内缩的桌面掩码（5%而非12%，避免切掉边缘红球）
        table_mask = self._create_light_table_mask(enhanced, table_info)

        all_positions_map = {}
        color_ranges = self.ball_detector.SNOOKER_COLOR_RANGES
        for lower, upper, color_name, color_hex, ball_type in color_ranges:
            adj_lower, adj_upper = self.ball_detector._get_adjusted_range(lower, upper)
            color_mask = cv2.inRange(hsv, adj_lower, adj_upper)
            if table_mask is not None:
                color_mask = cv2.bitwise_and(color_mask, color_mask, mask=table_mask)
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
            # ★ 只做开运算去噪，不做闭运算（避免合并密集排列的红球）
            color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_OPEN, kernel, iterations=1)
            contours, _ = cv2.findContours(color_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            # ★ 降低 min_area 和 min_radius 以覆盖缩小后的红球
            # 红球在暗光下面积更小，需要进一步放宽
            if ball_type == "red":
                min_area = max(6, int(15 * scale * scale))
            else:
                min_area = max(10, int(30 * scale * scale))
            for cnt in contours:
                area = cv2.contourArea(cnt)
                if area < min_area:
                    continue
                (x, y), radius = cv2.minEnclosingCircle(cnt)
                radius = int(radius)
                # ★ 放宽半径范围：缩小后红球半径约5-6px
                if radius < 4 or radius > 35:
                    continue
                perimeter = cv2.arcLength(cnt, True) + 1e-6
                circularity = 4 * np.pi * area / (perimeter * perimeter)
                # ★ 红球放宽圆形度（暗光下边缘模糊）
                circ_min = 0.35 if ball_type == "red" else 0.50
                if circularity < circ_min:
                    continue
                pos_key = (int(x) // 3, int(y) // 3)
                priority = {"color": 3, "cue": 2, "red": 1}.get(ball_type, 0)
                if pos_key in all_positions_map:
                    if priority <= all_positions_map[pos_key][1]:
                        continue
                orig_x = x / scale
                orig_y = y / scale
                orig_r = radius / scale
                all_positions_map[pos_key] = (
                    (orig_x, orig_y, orig_r, color_name, color_hex, ball_type), priority
                )

        all_candidates = [v[0] for v in all_positions_map.values()]

        # 二次去重（25px内合并）
        filtered = []
        used = [False] * len(all_candidates)
        for i, c1 in enumerate(all_candidates):
            if used[i]:
                continue
            best = c1
            best_priority = all_positions_map.get(
                (int(c1[0] / scale) // 3, int(c1[1] / scale) // 3), (c1, 0)
            )[1]
            for j, c2 in enumerate(all_candidates):
                if i == j or used[j]:
                    continue
                dist = np.sqrt((c1[0] - c2[0])**2 + (c1[1] - c2[1])**2)
                if dist < 25:
                    used[j] = True
                    prio_j = all_positions_map.get(
                        (int(c2[0] / scale) // 3, int(c2[1] / scale) // 3), (c2, 0)
                    )[1]
                    if prio_j > best_priority:
                        best = c2
                        best_priority = prio_j
            used[i] = True
            filtered.append(best)

        # 袋口过滤 + 桌面边界过滤（用完整table_corners排除边框外假球）
        result = []
        # 获取原始桌面角点坐标（映射回原始尺寸）
        full_corners = None
        if table_info.table_corners and len(table_info.table_corners) >= 4:
            pts_full = np.array(table_info.table_corners, dtype=np.float32)
            # table_corners 已经是原始帧坐标，不需要 scale 转换
            full_corners = pts_full.astype(np.int32)
        
        for cx, cy, cr, cn, ch, bt in filtered:
            # 袋口过滤
            near_pocket = any(
                np.sqrt((cx - p.x)**2 + (cy - p.y)**2) < p.radius * 2.0
                for p in pockets
            )
            if near_pocket:
                continue
            # ★ 桌面边界过滤：球心必须在完整桌面四边形内部（排除边框外假球）
            if full_corners is not None:
                if cv2.pointPolygonTest(full_corners, (float(cx), float(cy)), False) < 0:
                    continue
            result.append((cx, cy, cr, cn, ch, bt))
        return result

    def _create_light_table_mask(self, frame: np.ndarray, table_info: TableInfo) -> Optional[np.ndarray]:
        """创建轻度内缩的桌面掩码（5%而非12%），避免切掉边缘红球"""
        if len(table_info.table_corners) < 4:
            return None
        mask = np.zeros(frame.shape[:2], dtype=np.uint8)
        pts = np.array(table_info.table_corners, dtype=np.int32)
        # 内缩 5%（而非 12%），保留桌面边缘的球
        center = np.mean(pts, axis=0)
        shrunk_pts = (pts * 0.95 + center * 0.05).astype(np.int32)
        cv2.fillPoly(mask, [shrunk_pts], 255)
        return mask

    def _classify_candidates(self, frame: np.ndarray,
                              candidates: List[Tuple[float, float, float, str, str, str]]
                              ) -> Tuple[List[Ball], Optional[Ball], List[Ball]]:
        """对快速检测候选做 BGR 分类"""
        reds, cue_ball, colors = [], None, []
        for cx, cy, cr, cn, ch, bt in candidates:
            b = Ball(ball_id=-1, x=cx, y=cy, radius=cr,
                     color_name=cn, color_hex=ch, ball_type=bt, confidence=0.7)
            guessed = self._guess_snooker_ball(frame, b)

            if guessed == "cue":
                if cue_ball is None or b.confidence > cue_ball.confidence:
                    if cue_ball is not None:
                        cue_ball.ball_type = "red"; cue_ball.color_name = "红球"
                        reds.append(cue_ball)
                    b.ball_type = "cue"; b.color_name = "白球(母球)"; b.color_hex = "#FFFFFF"
                    cue_ball = b
            elif guessed == "red":
                b.ball_type = "red"; b.color_name = "红球"; b.color_hex = "#E03030"
                reds.append(b)
            elif guessed in ("yellow", "green", "brown", "blue", "pink", "black"):
                b.ball_type = "color"; b.color_name = self._snooker_color_name(guessed)
                colors.append(b)
            elif bt == "red":
                b.ball_type = "red"; b.color_name = "红球"; b.color_hex = "#E03030"
                reds.append(b)
            elif bt in ("color", "solid", "black"):
                b.ball_type = "color"; colors.append(b)
            elif bt == "cue":
                if cue_ball is None:
                    b.ball_type = "cue"; b.color_name = "白球(母球)"; b.color_hex = "#FFFFFF"
                    cue_ball = b
                else:
                    reds.append(b)
            else:
                reds.append(b)

        # 如果没有母球，尝试从 reds/colors 中找
        if cue_ball is None:
            for b in reds + colors:
                guessed = self._guess_snooker_ball(frame, b)
                if guessed == "cue":
                    b.ball_type = "cue"; b.color_name = "白球(母球)"; b.color_hex = "#FFFFFF"
                    cue_ball = b
                    if b in reds: reds.remove(b)
                    if b in colors: colors.remove(b)
                    break

        return reds, cue_ball, colors

    def _guess_snooker_ball(self, frame: np.ndarray, ball: Ball) -> str:
        """猜测未识别球的斯诺克类型（使用内60%区域 + BGR通道比辅助）
        
        ★ 增强版：增加光照自适应、环形区域采样、白球绿光补偿
        """
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        bgr = frame  # 保留 BGR 用于通道比判断
        cx, cy, r = int(ball.x), int(ball.y), int(ball.radius)

        y1 = max(0, cy - r)
        y2 = min(hsv.shape[0], cy + r)
        x1 = max(0, cx - r)
        x2 = min(hsv.shape[1], cx + r)

        if y2 <= y1 or x2 <= x1:
            return "unknown"

        roi_hsv = hsv[y1:y2, x1:x2]
        roi_bgr = bgr[y1:y2, x1:x2]
        if roi_hsv.size == 0:
            return "unknown"

        # 使用内 60% 区域避免绿色台面污染
        h_roi, w_roi = roi_hsv.shape[:2]
        cy_r, cx_r = h_roi // 2, w_roi // 2
        yy, xx = np.ogrid[:h_roi, :w_roi]
        dist_map = np.sqrt((xx - cx_r)**2 + (yy - cy_r)**2)
        
        # 多区域采样：中心区域 + 边缘环形区域
        inner_ratio = 0.55
        inner_mask = dist_map <= r * inner_ratio
        edge_mask = (dist_map > r * 0.70) & (dist_map <= r)

        center_h = roi_hsv[inner_mask, 0]
        center_s = roi_hsv[inner_mask, 1]
        center_v = roi_hsv[inner_mask, 2]
        center_b = roi_bgr[inner_mask, 0]
        center_g = roi_bgr[inner_mask, 1]
        center_r_bgr = roi_bgr[inner_mask, 2]
        
        edge_pixels_hsv = roi_hsv[edge_mask]
        
        if len(center_h) == 0:
            return "unknown"

        median_h = np.median(center_h)
        median_s = np.median(center_s)
        median_v = np.median(center_v)
        median_b = np.median(center_b)
        median_g = np.median(center_g)
        median_r = np.median(center_r_bgr)
        
        # 边缘统计（用于花色球判断）
        edge_colored_ratio = 0.0
        edge_median_h = 0
        if len(edge_pixels_hsv) > 5:
            # 真正有色像素（排除绿光照亮假色）
            edge_s_gt_55 = edge_pixels_hsv[:, 1] > 55
            edge_greenlit = (edge_pixels_hsv[:, 0] > 40) & (edge_pixels_hsv[:, 0] <= 88) & \
                           (edge_pixels_hsv[:, 1] > 55) & (edge_pixels_hsv[:, 1] <= 80)
            edge_true_colored = edge_s_gt_55 & (~edge_greenlit)
            edge_colored_ratio = np.mean(edge_true_colored)
            if np.any(edge_true_colored):
                edge_median_h = np.median(edge_pixels_hsv[edge_true_colored, 0])

        # --- 计算关键比值 ---
        max_bgr = max(median_r, median_g, median_b)
        min_bgr = min(median_r, median_g, median_b)
        bgr_range = max_bgr - min_bgr
        bgr_balance = bgr_range / max(max_bgr, 1)  # 0=完美均衡, 越大越不均衡
        r_g_ratio = median_r / max(median_g, 1)
        b_g_ratio = median_b / max(median_g, 1)
        r_b_ratio = median_r / max(median_b, 1)
        
        # ★ 光照级别判断
        is_very_dark = median_v < 55
        is_dark = median_v < 85
        is_normal = median_v >= 85

        # ============================================================
        # ★ 增强颜色判断：每种球独立判断，暗光场景放宽阈值
        # 核心原则：BGR通道比 > HSV色相，BGR在暗光下更稳定
        # ============================================================

        # --- 蓝球：B通道突出是核心特征 ---
        blue_bgr = (median_b > median_r * 1.15 and median_b > median_g * 1.06)
        blue_bgr_strong = (median_b > median_r * 1.25 and median_b > median_g * 1.12)
        blue_hsv = (90 <= median_h <= 140 and median_s > 30)
        # ★ 暗光放宽
        if is_dark:
            blue_bgr = (median_b > median_r * 1.10 and median_b > median_g * 1.03)
        
        if blue_bgr_strong:
            return "blue"
        if blue_bgr and blue_hsv:
            return "blue"
        if blue_hsv and median_b > median_r * 1.08 and median_b > median_g * 1.04:
            return "blue"
        if 90 <= median_h <= 140 and median_s > 40 and not (median_r < 45 and median_g < 45 and median_b < 45):
            return "blue"

        # --- 绿球：G通道突出是核心特征 ---
        green_bgr_strong = (median_g > median_r * 1.12 and median_g > median_b * 1.08)
        green_bgr_weak   = (median_g > median_r * 1.06 and median_g > median_b * 1.04)
        green_hsv = (38 <= median_h <= 90)
        green_not_black = (median_v > 50)
        # ★ 暗光放宽
        if is_dark:
            green_bgr_strong = (median_g > median_r * 1.08 and median_g > median_b * 1.05)
            green_bgr_weak   = (median_g > median_r * 1.04 and median_g > median_b * 1.02)
        
        if green_bgr_strong and green_not_black:
            return "green"
        if green_hsv and green_bgr_weak and green_not_black and median_s > 35:
            return "green"
        if green_hsv and median_s > 55 and median_v > 60:
            return "green"
        if green_hsv and median_g == max_bgr and median_s > 30 and median_v > 50:
            return "green"

        # --- 黄球：R和G都高且接近，B明显低 ---
        yellow_rg_close = (abs(median_r - median_g) < 0.20 * max(median_r, median_g, 1))
        yellow_b_low = (median_r > median_b * 1.15 and median_g > median_b * 1.15)
        yellow_hsv = (18 <= median_h <= 44)
        yellow_not_dark = (median_v > 50)
        
        if yellow_rg_close and yellow_b_low and yellow_not_dark:
            return "yellow"
        if yellow_hsv and median_s > 45 and yellow_not_dark:
            return "yellow"
        if yellow_hsv and yellow_b_low and median_s > 35 and yellow_not_dark:
            return "yellow"
        if yellow_hsv and yellow_rg_close and median_s > 25:
            return "yellow"

        # --- 棕球：R略>G，R/G比值小(1.05~1.45)，V中等偏低 ---
        brown_rg_ratio = (1.05 < r_g_ratio < 1.50)
        brown_hsv = (3 <= median_h <= 32)
        brown_v_range = (median_v < 200)
        # ★ 暗光放宽
        if is_dark:
            brown_rg_ratio = (1.03 < r_g_ratio < 1.55)
            brown_hsv = (2 <= median_h <= 35)
        
        if brown_rg_ratio and brown_hsv and brown_v_range and median_s > 20:
            if r_g_ratio < 1.42 or median_v < 170:
                return "brown"
        if median_r > median_g and r_g_ratio < 1.42 and brown_v_range:
            if median_s > 30 or (median_v < 175 and median_s > 18):
                return "brown"

        # --- 粉球：R和B都高，G低 ---
        # ★ 粉球关键：R≈B或R略>B，两者都明显>G
        pink_rb_high = (median_r > median_g * 1.06 and median_b > median_g * 1.01)
        pink_rb_close = (0.55 < r_b_ratio < 1.80)
        pink_hsv = (140 <= median_h <= 178)
        # ★ 暗光放宽
        if is_dark:
            pink_rb_high = (median_r > median_g * 1.04 and median_b > median_g * 0.98)
            pink_rb_close = (0.50 < r_b_ratio < 1.90)
        
        if pink_hsv and pink_rb_high and pink_rb_close and median_s > 25:
            return "pink"
        if pink_rb_high and pink_rb_close and median_s > 35:
            return "pink"
        if pink_hsv and median_s > 45 and pink_rb_close:
            return "pink"
        if pink_hsv and median_r > median_g * 1.04 and median_b > median_g * 0.92 and median_s > 25:
            return "pink"

        # --- 黑球：所有通道都很低 ---
        black_all_low = (median_r < 75 and median_g < 75 and median_b < 75)
        black_v_low = (median_v < 80)
        black_tight = (max_bgr < 95 and bgr_range < 22)
        # ★ 暗光放宽
        if is_dark:
            black_all_low = (median_r < 65 and median_g < 65 and median_b < 65)
            black_v_low = (median_v < 65)
            black_tight = (max_bgr < 80 and bgr_range < 18)
        
        if black_all_low and black_v_low:
            return "black"
        if black_tight:
            return "black"
        if median_v < 50:
            return "black"

        # --- 母球/白球：三通道均衡且都偏高 ---
        # ★ 增强：考虑绿光补偿
        cue_balanced = (bgr_balance < 0.22)
        cue_bright = (median_v > 120)
        cue_low_s = (median_s < 75)
        cue_not_red = (not (median_r > median_g * 1.25))
        # 绿光染色补偿：被绿光照亮的白球 H在40-88, S偏高, V偏低
        # 但 BGR 三通道仍均衡
        cue_greenlit = (40 <= median_h <= 88 and bgr_balance < 0.22 and 
                       max_bgr > 90 and cue_not_red)
        
        if cue_balanced and cue_bright and cue_low_s and cue_not_red:
            return "cue"
        if median_s < 55 and median_v > 140 and bgr_range < 45:
            return "cue"
        if max_bgr > 120 and bgr_balance < 0.20 and median_s < 70:
            return "cue"
        if max_bgr > 130 and bgr_range < 60 and median_s < 85 and cue_not_red:
            return "cue"
        # ★ 绿光染色白球
        if cue_greenlit and median_s < 80 and max_bgr > 100:
            return "cue"
        # ★ 暗光白球
        if is_dark and bgr_balance < 0.18 and max_bgr > 80 and median_s < 65:
            return "cue"

        # --- 红球：R通道显著高于G和B ---
        # ★ 红球关键：R>>G且R>>B（B很低），这是和粉球的核心区别
        red_r_dominant = (median_r > median_g * 1.25 and median_r > median_b * 1.20)
        red_b_low = (median_b < median_r * 0.90)  # B明显低于R
        red_hsv = (median_h < 15 or median_h > 165)
        red_not_pink = (r_b_ratio > 1.60)  # R远大于B（区别于粉球R≈B）
        # ★ 暗光放宽
        if is_dark:
            red_r_dominant = (median_r > median_g * 1.18 and median_r > median_b * 1.12)
            red_b_low = (median_b < median_r * 0.92)
            red_hsv = (median_h < 18 or median_h > 162)
            red_not_pink = (r_b_ratio > 1.45)
        
        if red_r_dominant and red_b_low and red_not_pink:
            return "red"
        if red_hsv and median_s > 45 and red_not_pink and median_r > median_g * 1.15:
            return "red"
        if red_hsv and median_s > 55 and median_r > median_b * 1.25:
            return "red"
        # ★ 暗光弱红球
        if is_dark and median_h < 20 and median_r > median_g * 1.12 and median_b < median_r * 0.93:
            return "red"
        if is_dark and median_h > 160 and median_r > median_g * 1.12 and median_b < median_r * 0.93:
            return "red"
        # ★ 边缘颜色辅助：边缘有色且偏红 → 红球
        if edge_colored_ratio > 0.10 and (edge_median_h < 12 or edge_median_h > 168):
            if median_r > median_g * 1.10:
                return "red"

        return "unknown"

    def _search_missing_colors(self, frame: np.ndarray, table_info: TableInfo,
                                pockets: List[Pocket],
                                missing: set) -> List[Ball]:
        """
        专项搜索漏检的彩球
        
        策略：
        1. 针对每种缺失颜色，使用更宽松的参数在桌面区域内搜索
        2. 降低圆形度、梯度等阈值
        3. 搜索已有球之间的空白区域（彩球通常距离较远）
        """
        extra_balls = []
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        bgr = frame.copy()

        # 获取桌面掩码
        table_mask = np.zeros(frame.shape[:2], dtype=np.uint8)
        if table_info.table_corners and len(table_info.table_corners) >= 4:
            corners = np.array(table_info.table_corners, dtype=np.int32)
            cv2.fillPoly(table_mask, [corners], 255)

        # 已检测到的球的位置（用于排除）
        h, w = frame.shape[:2]

        # 斯诺克彩球在 BGR 空间的宽松颜色范围
        # (lower_bgr, upper_bgr, color_name, color_hex, ball_type)
        missing_search_ranges = {
            "yellow": (np.array([0, 200, 200]), np.array([100, 255, 255]), "黄球(2分)", "#E0E030", "color"),
            "green":  (np.array([0, 120, 0]),   np.array([120, 255, 120]), "绿球(3分)", "#30A030", "color"),
            "brown":  (np.array([20, 40, 80]),  np.array([100, 140, 180]), "棕球(4分)", "#8B4513", "color"),
            "blue":   (np.array([140, 0, 0]),   np.array([255, 120, 100]), "蓝球(5分)", "#3030E0", "color"),
            "pink":   (np.array([100, 30, 160]), np.array([255, 150, 255]), "粉球(6分)", "#E080B0", "color"),
            "black":  (np.array([0, 0, 0]),     np.array([60, 60, 60]),    "黑球(7分)", "#202020", "color"),
            "cue":    (np.array([180, 180, 180]), np.array([255, 255, 255]), "白球(母球)", "#FFFFFF", "cue"),
        }

        for color_key in missing:
            if color_key not in missing_search_ranges:
                continue

            lower_bgr, upper_bgr, cname, chex, ctype = missing_search_ranges[color_key]

            # 创建 BGR 颜色掩码
            color_mask = cv2.inRange(bgr, lower_bgr, upper_bgr)
            color_mask = cv2.bitwise_and(color_mask, color_mask, mask=table_mask)

            # 形态学处理
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
            color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_OPEN, kernel, iterations=1)
            color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_CLOSE, kernel, iterations=1)

            # 宽松的 HoughCircles 检测
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            circles = cv2.HoughCircles(
                gray, cv2.HOUGH_GRADIENT,
                dp=1.2, minDist=15,
                param1=25, param2=12,
                minRadius=8, maxRadius=22
            )

            if circles is not None:
                circles = np.round(circles[0, :]).astype(int)
                for cx, cy, cr in circles:
                    if cr > 22 or cr < 7:
                        continue

                    # 检查是否在桌面内
                    if table_mask[cy, cx] == 0:
                        continue

                    # 检查是否靠近袋口
                    near_pocket = False
                    for p in pockets:
                        if np.sqrt((cx - p.x)**2 + (cy - p.y)**2) < p.radius * 2.0:
                            near_pocket = True
                            break
                    if near_pocket:
                        continue

                    # 检查是否与已有球重叠
                    y1, y2 = max(0, cy - cr), min(h, cy + cr)
                    x1, x2 = max(0, cx - cr), min(w, cx + cr)
                    if y2 <= y1 or x2 <= x1:
                        continue
                    roi = bgr[y1:y2, x1:x2]

                    # 用 _guess_snooker_ball 验证颜色
                    temp_ball = Ball(ball_id=-1, x=cx, y=cy, radius=cr,
                                     color_name=cname, color_hex=chex, ball_type=ctype, confidence=0.7)
                    guessed = self._guess_snooker_ball(frame, temp_ball)

                    # 检查颜色是否匹配目标
                    if guessed == color_key:
                        extra_balls.append(Ball(
                            ball_id=-1, x=float(cx), y=float(cy), radius=float(cr),
                            color_name=cname, color_hex=chex, ball_type=ctype,
                            confidence=0.8
                        ))
                        print(f"    [专项] 找到遗漏 {color_key}: ({cx}, {cy}) r={cr}")
                        break  # 每种颜色只找 1 颗

        return extra_balls

    def _search_all_balls(self, frame: np.ndarray, table_info: TableInfo,
                           pockets: List[Pocket],
                           existing_balls: List[Ball]) -> List[Ball]:
        """
        全局兜底搜索：当 BallDetector 检测到的球数太少时，用 HoughCircles 全量搜索
        
        与 _search_missing_colors 不同，此方法：
        1. 不按颜色过滤，先找到所有可能的圆
        2. 对每个圆用 _guess_snooker_ball 分类
        3. 排除与已有球重叠的候选
        4. 排除袋口附近的候选
        5. ★ 使用多组 HoughCircles 参数提高召回率
        """
        extra_balls = []
        h, w = frame.shape[:2]

        # 桌面掩码
        table_mask = np.zeros((h, w), dtype=np.uint8)
        if table_info.table_corners and len(table_info.table_corners) >= 4:
            corners = np.array(table_info.table_corners, dtype=np.int32)
            cv2.fillPoly(table_mask, [corners], 255)

        # 灰度图
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        
        # ★ 光照评估
        gray_median = np.median(gray)
        is_dark = gray_median < 80
        is_very_dark = gray_median < 50
        
        # ★ 多组 HoughCircles 参数，逐步放宽以捕获更多候选
        all_circles_list = []
        hough_params = [
            # (dp, minDist, param1, param2, minRadius, maxRadius)
            (1.2, 15, 30, 14, 8, 22),   # 标准参数
            (1.2, 12, 20, 12, 7, 24),   # 放宽 minDist, param2
        ]
        if is_dark:
            hough_params.extend([
                (1.2, 10, 18, 10, 6, 25),   # 暗光放宽
            ])
        if is_very_dark:
            hough_params.extend([
                (1.2, 8, 15, 8, 5, 26),     # 极暗大幅放宽
            ])
        
        for dp, md, p1, p2, min_r, max_r in hough_params:
            circles = cv2.HoughCircles(
                gray, cv2.HOUGH_GRADIENT,
                dp=dp, minDist=md,
                param1=p1, param2=p2,
                minRadius=min_r, maxRadius=max_r
            )
            if circles is not None:
                all_circles_list.extend(np.round(circles[0, :]).astype(int).tolist())
        
        if not all_circles_list:
            print("    [兜底] HoughCircles 未找到任何圆")
            return extra_balls
        
        # ★ 去重：合并距离 < 12px 的圆
        deduped = []
        for c in all_circles_list:
            cx, cy, cr = c
            merged = False
            for i, (dx, dy, dr) in enumerate(deduped):
                if np.sqrt((cx - dx)**2 + (cy - dy)**2) < 12:
                    # 保留置信度更高的（由检测参数决定，简单用半径加权）
                    deduped[i] = ((dx + cx) / 2, (dy + cy) / 2, max(dr, cr))
                    merged = True
                    break
            if not merged:
                deduped.append((float(cx), float(cy), float(cr)))
        
        circles = [(int(c[0]), int(c[1]), int(c[2])) for c in deduped]

        # 已有球的位置集合（用于排除重叠）
        existing_positions = [(int(b.x), int(b.y), int(b.radius)) for b in existing_balls]

        for cx, cy, cr in circles:
            if cr < 6 or cr > 24:
                continue

            # 检查是否在桌面内
            if table_mask[cy, cx] == 0:
                continue

            # 检查是否靠近袋口
            near_pocket = False
            for p in pockets:
                if np.sqrt((cx - p.x)**2 + (cy - p.y)**2) < p.radius * 2.2:
                    near_pocket = True
                    break
            if near_pocket:
                continue

            # 检查是否与已有球重叠（< 0.55倍半径和 → 排除，更严格）
            overlap = False
            for ex, ey, er in existing_positions:
                dist = np.sqrt((cx - ex)**2 + (cy - ey)**2)
                if dist < (cr + er) * 0.55:
                    overlap = True
                    break
            if overlap:
                continue

            # 用 _guess_snooker_ball 分类
            temp_ball = Ball(ball_id=-1, x=float(cx), y=float(cy), radius=float(cr),
                             color_name="未知", color_hex="#888888", ball_type="unknown", confidence=0.5)
            guessed = self._guess_snooker_ball(frame, temp_ball)

            if guessed == "unknown":
                # 无法确定时用 _score_as_cue 判断是否母球
                cue_score = self._score_as_cue(frame, cx, cy, cr)
                if cue_score > 0.45:
                    extra_balls.append(Ball(
                        ball_id=-1, x=float(cx), y=float(cy), radius=float(cr),
                        color_name="白球(母球)", color_hex="#FFFFFF", ball_type="cue",
                        confidence=0.45
                    ))
                else:
                    # 仍然无法确定，归为红球候选
                    extra_balls.append(Ball(
                        ball_id=-1, x=float(cx), y=float(cy), radius=float(cr),
                        color_name="红球", color_hex="#E03030", ball_type="red",
                        confidence=0.4
                ))
            elif guessed == "cue":
                extra_balls.append(Ball(
                    ball_id=-1, x=float(cx), y=float(cy), radius=float(cr),
                    color_name="白球(母球)", color_hex="#FFFFFF", ball_type="cue",
                    confidence=0.5
                ))
            elif guessed == "red":
                extra_balls.append(Ball(
                    ball_id=-1, x=float(cx), y=float(cy), radius=float(cr),
                    color_name="红球", color_hex="#E03030", ball_type="red",
                    confidence=0.5
                ))
            elif guessed in ("yellow", "green", "brown", "blue", "pink", "black"):
                extra_balls.append(Ball(
                    ball_id=-1, x=float(cx), y=float(cy), radius=float(cr),
                    color_name=self._snooker_color_name(guessed),
                    color_hex={"yellow": "#E0E030", "green": "#30A030", "brown": "#8B4513",
                               "blue": "#3030E0", "pink": "#E080B0", "black": "#202020"}.get(guessed, "#888888"),
                    ball_type="color",
                    confidence=0.5
                ))

        print(f"    [兜底] 从 {len(circles)} 个圆中提取了 {len(extra_balls)} 个新球")
        return extra_balls

    def _deduplicate_colors(self, color_balls: List[Ball],
                             frame: np.ndarray) -> List[Ball]:
        """彩球去重：每种颜色最多保留 1 颗"""
        color_groups = defaultdict(list)
        for b in color_balls:
            short = self._get_color_short(b.color_name)
            if short in ("黄", "绿", "棕", "蓝", "粉", "黑"):
                color_groups[short].append(b)
            else:
                # 不确定的，用颜色猜测
                guessed = self._guess_snooker_ball(frame, b)
                if guessed in ("yellow", "green", "brown", "blue", "pink", "black"):
                    short_map = {"yellow": "黄", "green": "绿", "brown": "棕",
                                  "blue": "蓝", "pink": "粉", "black": "黑"}
                    color_groups[short_map[guessed]].append(b)

        result = []
        for color_name, group in color_groups.items():
            # 保留置信度最高的
            best = max(group, key=lambda b: b.confidence)
            result.append(best)

        return result

    def _deduplicate_reds(self, red_balls: List[Ball]) -> List[Ball]:
        """红球去重：去除重叠的球（无论数量多少都要去重）"""
        # 按置信度排序
        red_balls.sort(key=lambda b: b.confidence, reverse=True)
        result = []
        for b in red_balls:
            # 检查是否与已有球重叠
            overlap = False
            for rb in result:
                dist = np.sqrt((b.x - rb.x)**2 + (b.y - rb.y)**2)
                # ★ 严格去重：两球圆心距 < 半径和的 55%，认为是同一球（原 70%）
                if dist < (b.radius + rb.radius) * 0.55:
                    overlap = True
                    break
            if not overlap:
                result.append(b)
            if len(result) >= 15:
                break

        return result

    def _number_red_balls(self, red_balls: List[Ball]) -> List[Ball]:
        """
        给红球编号 R1~R15
        排序规则：从上到下（y 坐标），同一行从左到右（x 坐标）
        三角形开球区域：V 形排列 → 先按 y 分组（每行），行内按 x 排序
        """
        if not red_balls:
            return red_balls

        # 先按 y 坐标排序（从上到下）
        sorted_reds = sorted(red_balls, key=lambda b: (b.y, b.x))
        return sorted_reds

    def _match_red_to_anchors(self, detected_reds: List[Ball]) -> Dict[int, int]:
        """
        将当前帧检测到的红球与初始锚点做距离匹配，返回 {id(rb): red_number}
        
        使用匈牙利算法做最优匹配，确保每个锚点最多匹配一个红球，
        每个红球最多匹配一个锚点。
        """
        if not detected_reds or not self._red_anchor_positions:
            return {}

        # 锚点列表：[(red_number, (ax, ay, ar)), ...]
        anchors = list(self._red_anchor_positions.items())
        n_reds = len(detected_reds)
        n_anchors = len(anchors)

        # 构建距离矩阵：行=检测红球，列=锚点
        cost = np.full((n_reds, n_anchors), 1e6, dtype=np.float64)
        max_dist = 60.0  # 最大允许的匹配距离（球移动后的合理范围）

        for i, rb in enumerate(detected_reds):
            rx, ry = rb.x, rb.y
            for j, (rn, (ax, ay, ar)) in enumerate(anchors):
                dist = np.sqrt((rx - ax)**2 + (ry - ay)**2)
                if dist < max_dist:
                    cost[i, j] = dist

        # 匈牙利算法最优匹配
        result = {}
        if HAS_SCIPY:
            from scipy.optimize import linear_sum_assignment
            row_ind, col_ind = linear_sum_assignment(cost)
            for i, j in zip(row_ind, col_ind):
                if cost[i, j] < max_dist:
                    result[id(detected_reds[i])] = anchors[j][0]
        else:
            # 贪心匹配
            used_anchors = set()
            pairs = []
            for i in range(n_reds):
                for j in range(n_anchors):
                    if cost[i, j] < 1e6:
                        pairs.append((cost[i, j], i, j))
            pairs.sort()
            for _, i, j in pairs:
                if j not in used_anchors and id(detected_reds[i]) not in result:
                    result[id(detected_reds[i])] = anchors[j][0]
                    used_anchors.add(j)

        return result

    def _get_color_short(self, color_name: str) -> str:
        """从颜色名提取简称"""
        if not color_name:
            return "?"
        for key in ["黄", "绿", "棕", "蓝", "粉", "黑", "白", "红"]:
            if key in color_name:
                return key
        return "?"

    def _snooker_color_name(self, color_key: str) -> str:
        """颜色键 → 斯诺克颜色名"""
        mapping = {
            "yellow": "黄球(2分)", "green": "绿球(3分)",
            "brown": "棕球(4分)", "blue": "蓝球(5分)",
            "pink": "粉球(6分)", "black": "黑球(7分)"
        }
        return mapping.get(color_key, color_key)

    def _get_brightness(self, frame: np.ndarray, cx: int, cy: int, r: int) -> float:
        """获取球区域的亮度均值"""
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        y1, y2 = max(0, cy - r), min(hsv.shape[0], cy + r)
        x1, x2 = max(0, cx - r), min(hsv.shape[1], cx + r)
        if y2 <= y1 or x2 <= x1:
            return 0
        roi = hsv[y1:y2, x1:x2, 2]
        return float(np.mean(roi)) if roi.size > 0 else 0

    def _score_as_cue(self, frame: np.ndarray, cx: int, cy: int, r: int) -> float:
        """
        评估一个球区域有多像母球（综合评分 0~1）
        
        关键指标：
        1. BGR 三通道均衡度（母球 R≈G≈B）
        2. 亮度高
        3. 饱和度低
        4. 红球特征排除（R 不能显著大于 G）
        """
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        bgr = frame

        y1, y2 = max(0, cy - r), min(frame.shape[0], cy + r)
        x1, x2 = max(0, cx - r), min(frame.shape[1], cx + r)
        if y2 <= y1 or x2 <= x1:
            return 0.0

        roi_hsv = hsv[y1:y2, x1:x2]
        roi_bgr = bgr[y1:y2, x1:x2]

        # 使用内 60% 区域
        h_roi, w_roi = roi_hsv.shape[:2]
        cy_r, cx_r = h_roi // 2, w_roi // 2
        yy, xx = np.ogrid[:h_roi, :w_roi]
        inner_mask = np.sqrt((xx - cx_r)**2 + (yy - cy_r)**2) <= r * 0.60

        center_h = roi_hsv[inner_mask, 0]
        center_s = roi_hsv[inner_mask, 1]
        center_v = roi_hsv[inner_mask, 2]
        center_b = roi_bgr[inner_mask, 0]
        center_g = roi_bgr[inner_mask, 1]
        center_r_bgr = roi_bgr[inner_mask, 2]

        if len(center_h) == 0:
            return 0.0

        median_s = np.median(center_s)
        median_v = np.median(center_v)
        median_b = np.median(center_b)
        median_g = np.median(center_g)
        median_r = np.median(center_r_bgr)

        max_bgr = max(median_r, median_g, median_b)
        min_bgr = min(median_r, median_g, median_b)
        bgr_range = max_bgr - min_bgr
        bgr_balance = bgr_range / max(max_bgr, 1)

        score = 0.0

        # 1. BGR 均衡度 (0~0.35)
        #    完全均衡(三通道一样)→高分，差异越大→低分
        if bgr_balance < 0.10:
            score += 0.35
        elif bgr_balance < 0.15:
            score += 0.30
        elif bgr_balance < 0.20:
            score += 0.20
        elif bgr_balance < 0.25:
            score += 0.10

        # 2. 亮度 (0~0.25)
        if median_v > 180:
            score += 0.25
        elif median_v > 155:
            score += 0.20
        elif median_v > 130:
            score += 0.12
        elif median_v > 100:
            score += 0.05

        # 3. 低饱和度 (0~0.20)
        if median_s < 30:
            score += 0.20
        elif median_s < 50:
            score += 0.15
        elif median_s < 70:
            score += 0.08

        # 4. BGR 通道总体亮度 (0~0.20)
        if max_bgr > 170:
            score += 0.20
        elif max_bgr > 140:
            score += 0.15
        elif max_bgr > 110:
            score += 0.08

        # 5. 红球特征惩罚：R 显著大于 G → 扣分
        if median_r > median_g * 1.30:
            score -= 0.35
        elif median_r > median_g * 1.15:
            score -= 0.20
        elif median_r > median_g * 1.05:
            score -= 0.08

        # 6. 高饱和度惩罚（红球/彩球特征）
        if median_s > 80:
            score -= 0.25
        elif median_s > 65:
            score -= 0.12

        return max(0.0, min(1.0, score))


# ============================================================
# 斯诺克规则引擎 —— 实时判定比赛状态
# ============================================================

class GamePhase(Enum):
    """斯诺克比赛阶段"""
    BREAK_OFF = auto()       # 开球（比赛刚开始）
    RED_ON = auto()          # 应击打红球
    COLOR_ON = auto()        # 应击打彩球（刚进了一颗红球）
    COLOR_NOMINATED = auto() # 已指定彩球
    FREE_BALL = auto()       # 自由球
    COLORS_CLEARANCE = auto() # 清彩阶段（所有红球已进袋）
    FRAME_OVER = auto()      # 本局结束

class SnookerRuleEngine:
    """
    斯诺克比赛规则引擎
    
    核心规则：
    1. 交替击球：红球→彩球→红球→彩球...（一红一彩交替）
    2. 红球进袋不取出（留在袋中），彩球进袋后重新摆回点位
    3. 所有红球进袋后，按分值顺序清彩球（黄2→绿3→棕4→蓝5→粉6→黑7）
    4. 犯规：击错球、母球落袋、未击中球等
    5. 得分：红球1分，彩球按分值计分
    
    状态机：
    ┌──────────┐  红球进袋   ┌──────────┐
    │  RED_ON  │───────────→│ COLOR_ON │
    │ (应击红球)│←───────────│(应击彩球) │
    └──────────┘  彩球进袋   └──────────┘
         │                        │
         │ 所有红球进袋           │
         ↓                        ↓
    ┌──────────────┐    ┌──────────────┐
    │COLORS_CLEARANCE│   │ FRAME_OVER  │
    │ (清彩阶段)     │──→│  (本局结束)  │
    └──────────────┘    └──────────────┘
    """
    
    # 彩球分值映射
    COLOR_SCORES = {"黄": 2, "绿": 3, "棕": 4, "蓝": 5, "粉": 6, "黑": 7}
    # 清彩阶段击球顺序（按分值从低到高）
    CLEARANCE_ORDER = ["黄", "绿", "棕", "蓝", "粉", "黑"]
    
    def __init__(self):
        self.phase: GamePhase = GamePhase.BREAK_OFF
        self.player_a_score: int = 0
        self.player_b_score: int = 0
        self.current_player: str = "A"  # "A" 或 "B"
        self.break_score: int = 0       # 当前单杆得分
        
        # 红球状态追踪
        self.reds_on_table: int = 15    # 桌面上剩余红球数
        self.consecutive_reds: int = 0  # 连续进红球数（用于检测犯规：不能连续击红球）
        
        # 上一杆击球记录
        self.last_pocketed_type: Optional[str] = None  # "red" | "color"
        self.last_pocketed_color: Optional[str] = None  # 上一杆进的彩球颜色
        self.last_pocketed_frame: int = -1
        
        # 彩球状态
        self.colors_on_table: Set[str] = {"黄", "绿", "棕", "蓝", "粉", "黑"}
        self.colors_pocketed_this_cycle: Set[str] = set()  # 本轮已进袋的彩球（将被放回）
        
        # 犯规记录
        self.foul_count: int = 0
        self.foul_points_awarded: int = 0  # 最近一次犯规罚分
        
        # 帧级事件日志
        self.events: List[Dict[str, Any]] = []
        
        # 母球位置追踪（用于犯规判定）
        self.cue_ball_active: bool = True
        self.cue_ball_position: Optional[Tuple[float, float]] = None
        
    def reset(self):
        """重置规则引擎（新一局开始）"""
        self.phase = GamePhase.BREAK_OFF
        self.player_a_score = 0
        self.player_b_score = 0
        self.current_player = "A"
        self.break_score = 0
        self.reds_on_table = 15
        self.consecutive_reds = 0
        self.last_pocketed_type = None
        self.last_pocketed_color = None
        self.last_pocketed_frame = -1
        self.colors_on_table = {"黄", "绿", "棕", "蓝", "粉", "黑"}
        self.colors_pocketed_this_cycle = set()
        self.foul_count = 0
        self.foul_points_awarded = 0
        self.cue_ball_active = True
        self.cue_ball_position = None
        self.events = []
        
    def process_frame(self, balls: List['SnookerBall'], frame_idx: int,
                      pockets: List[Pocket] = None) -> Dict[str, Any]:
        """
        处理当前帧，返回事件信息
        
        参数:
          balls: 当前所有球的列表（含 is_active 状态）
          frame_idx: 当前帧号
          pockets: 袋口列表（用于母球落袋检测）
        
        返回: 事件字典 {event, phase, player, scores, ...}
        """
        events_this_frame = []
        
        # 检测新进袋的球
        newly_pocketed = self._detect_newly_pocketed(balls, frame_idx)
        
        if newly_pocketed:
            for ball in newly_pocketed:
                event = self._handle_pocketed_ball(ball, frame_idx)
                if event:
                    events_this_frame.append(event)
        
        # 检测母球落袋（犯规）
        cue_ball = self._find_cue_ball(balls)
        if cue_ball is not None:
            self.cue_ball_position = (cue_ball.x, cue_ball.y)
            if not cue_ball.is_active and self.cue_ball_active:
                self.cue_ball_active = False
                event = self._handle_cue_ball_pocketed(frame_idx)
                events_this_frame.append(event)
            elif cue_ball.is_active:
                self.cue_ball_active = True
        
        # 更新比赛阶段
        self._update_phase()
        
        return {
            "frame": frame_idx,
            "phase": self.phase.name,
            "current_player": self.current_player,
            "player_a_score": self.player_a_score,
            "player_b_score": self.player_b_score,
            "break_score": self.break_score,
            "reds_on_table": self.reds_on_table,
            "colors_on_table": sorted(list(self.colors_on_table)),
            "foul_count": self.foul_count,
            "events": events_this_frame,
        }
    
    def _find_cue_ball(self, balls: List['SnookerBall']) -> Optional['SnookerBall']:
        """查找母球"""
        for b in balls:
            if b.ball_type == "cue":
                return b
        return None
    
    def _detect_newly_pocketed(self, balls: List['SnookerBall'], 
                                frame_idx: int) -> List['SnookerBall']:
        """检测当前帧新进袋的球（排除之前已进袋的）"""
        newly = []
        for b in balls:
            if not b.is_active and b.pocketed_frame == frame_idx:
                newly.append(b)
        return newly
    
    def _handle_pocketed_ball(self, ball: 'SnookerBall', 
                               frame_idx: int) -> Optional[Dict[str, Any]]:
        """处理进袋球，判定是否合法并计分"""
        ball_type = ball.ball_type
        color_short = self._get_color_short(ball)
        
        event = {
            "type": "pocketed",
            "frame": frame_idx,
            "ball_label": ball.snooker_label,
            "ball_type": ball_type,
            "color": color_short,
            "score_value": ball.score_value,
        }
        
        # === 开球阶段 → 进入正常比赛 ===
        if self.phase == GamePhase.BREAK_OFF:
            self.phase = GamePhase.RED_ON
            self._award_points(ball.score_value, ball_type, color_short, frame_idx)
            self.last_pocketed_type = ball_type
            self.last_pocketed_color = color_short
            self.last_pocketed_frame = frame_idx
            event["result"] = "valid"
            event["phase_transition"] = f"BREAK_OFF → RED_ON"
            self._log_event(event)
            return event
        
        # === 红球阶段 (RED_ON) ===
        if self.phase == GamePhase.RED_ON:
            if ball_type == "red":
                # 合法：进了红球
                self.reds_on_table = max(0, self.reds_on_table - 1)
                self.consecutive_reds += 1
                self._award_points(1, "red", "红", frame_idx)
                self.last_pocketed_type = "red"
                self.last_pocketed_color = None
                self.last_pocketed_frame = frame_idx
                
                # 切换到彩球阶段
                self.phase = GamePhase.COLOR_ON
                event["result"] = "valid"
                event["phase_transition"] = "RED_ON → COLOR_ON"
                
                # 检查是否所有红球已进袋
                if self.reds_on_table <= 0:
                    self.phase = GamePhase.COLORS_CLEARANCE
                    event["phase_transition"] += " → COLORS_CLEARANCE"
                    
            elif ball_type == "color":
                # 犯规：红球阶段进了彩球
                penalty = max(4, ball.score_value)
                self._apply_foul(penalty, f"红球阶段误进彩球({ball.snooker_label})", frame_idx)
                self._switch_player()
                self.last_pocketed_type = "color"
                self.last_pocketed_color = color_short
                self.last_pocketed_frame = frame_idx
                event["result"] = "foul"
                event["foul_points"] = penalty
                event["foul_reason"] = "应在红球阶段击打红球"
                
            elif ball_type == "cue":
                # 母球进袋已在 _handle_cue_ball_pocketed 中处理
                event["result"] = "foul_cue"
                
            self._log_event(event)
            return event
        
        # === 彩球阶段 (COLOR_ON) ===
        if self.phase == GamePhase.COLOR_ON:
            if ball_type == "color":
                # 合法：进了彩球
                self._award_points(ball.score_value, "color", color_short, frame_idx)
                self.last_pocketed_type = "color"
                self.last_pocketed_color = color_short
                self.last_pocketed_frame = frame_idx
                self.colors_pocketed_this_cycle.add(color_short)
                
                # 切换到红球阶段
                if self.reds_on_table > 0:
                    self.phase = GamePhase.RED_ON
                    event["phase_transition"] = "COLOR_ON → RED_ON"
                else:
                    self.phase = GamePhase.COLORS_CLEARANCE
                    event["phase_transition"] = "COLOR_ON → COLORS_CLEARANCE"
                event["result"] = "valid"
                
            elif ball_type == "red":
                # 犯规：彩球阶段进了红球
                penalty = max(4, 7)
                self._apply_foul(penalty, f"彩球阶段误进红球({ball.snooker_label})", frame_idx)
                self._switch_player()
                self.last_pocketed_type = "red"
                self.last_pocketed_color = None
                self.last_pocketed_frame = frame_idx
                event["result"] = "foul"
                event["foul_points"] = penalty
                event["foul_reason"] = "应在彩球阶段击打彩球"
                
            self._log_event(event)
            return event
        
        # === 清彩阶段 (COLORS_CLEARANCE) ===
        if self.phase == GamePhase.COLORS_CLEARANCE:
            if ball_type == "color":
                # 检查是否按顺序击打
                expected_color = self._get_expected_clearance_color()
                if color_short == expected_color:
                    # 合法：按顺序进彩球
                    self._award_points(ball.score_value, "color", color_short, frame_idx)
                    self.colors_on_table.discard(color_short)
                    self.last_pocketed_type = "color"
                    self.last_pocketed_color = color_short
                    self.last_pocketed_frame = frame_idx
                    event["result"] = "valid"
                    
                    # 检查是否所有彩球已清完
                    if not self.colors_on_table:
                        self.phase = GamePhase.FRAME_OVER
                        event["phase_transition"] = "COLORS_CLEARANCE → FRAME_OVER"
                else:
                    # 犯规：未按顺序击打
                    penalty = max(4, ball.score_value)
                    self._apply_foul(penalty, f"未按顺序击打彩球(应击{expected_color}, 进了{color_short})", frame_idx)
                    self._switch_player()
                    event["result"] = "foul"
                    event["foul_points"] = penalty
                    event["foul_reason"] = f"清彩阶段应击打{expected_color}球"
                    
            elif ball_type == "red":
                # 清彩阶段不应该有红球了，但如果有则犯规
                penalty = 7
                self._apply_foul(penalty, "清彩阶段进红球", frame_idx)
                self._switch_player()
                event["result"] = "foul"
                event["foul_points"] = penalty
                
            self._log_event(event)
            return event
        
        self._log_event(event)
        return event
    
    def _handle_cue_ball_pocketed(self, frame_idx: int) -> Dict[str, Any]:
        """处理母球落袋（犯规）"""
        penalty = 4  # 母球落袋至少罚4分
        self._apply_foul(penalty, "母球落袋", frame_idx)
        self._switch_player()
        
        event = {
            "type": "foul",
            "frame": frame_idx,
            "foul_type": "cue_ball_pocketed",
            "foul_points": penalty,
            "foul_reason": "母球落袋",
            "result": "foul",
        }
        self._log_event(event)
        return event
    
    def _award_points(self, points: int, ball_type: str, color: str, frame_idx: int):
        """给当前玩家加分"""
        if self.current_player == "A":
            self.player_a_score += points
        else:
            self.player_b_score += points
        self.break_score += points
        
        event = {
            "type": "score",
            "frame": frame_idx,
            "player": self.current_player,
            "points": points,
            "ball_type": ball_type,
            "color": color,
            "player_a_total": self.player_a_score,
            "player_b_total": self.player_b_score,
        }
        self._log_event(event)
    
    def _apply_foul(self, penalty: int, reason: str, frame_idx: int):
        """应用犯规罚分"""
        self.foul_count += 1
        self.foul_points_awarded = penalty
        self.break_score = 0  # 犯规后单杆得分归零
        
        # 罚分加到对方
        if self.current_player == "A":
            self.player_b_score += penalty
        else:
            self.player_a_score += penalty
        
        event = {
            "type": "foul",
            "frame": frame_idx,
            "penalty_points": penalty,
            "reason": reason,
            "player_a_total": self.player_a_score,
            "player_b_total": self.player_b_score,
        }
        self._log_event(event)
        print(f"  [犯规] 帧#{frame_idx}: {reason} (罚{penalty}分, 给{'B' if self.current_player == 'A' else 'A'})")
    
    def _switch_player(self):
        """交换击球权"""
        self.current_player = "B" if self.current_player == "A" else "A"
        self.break_score = 0
        print(f"  [换手] 击球权交换 → 选手{self.current_player}")
    
    def _update_phase(self):
        """根据桌面状态更新比赛阶段"""
        if self.reds_on_table <= 0 and self.phase not in (GamePhase.COLORS_CLEARANCE, GamePhase.FRAME_OVER):
            self.phase = GamePhase.COLORS_CLEARANCE
            print(f"  [阶段] 所有红球已进袋 → 清彩阶段")
    
    def _get_expected_clearance_color(self) -> Optional[str]:
        """获取清彩阶段应击打的下一颗彩球颜色"""
        for color in self.CLEARANCE_ORDER:
            if color in self.colors_on_table:
                return color
        return None
    
    def _get_color_short(self, ball: 'SnookerBall') -> str:
        """从球对象提取颜色简称"""
        label = ball.snooker_label or ""
        for key in ["黄", "绿", "棕", "蓝", "粉", "黑", "红"]:
            if key in label:
                return key
        color_name = ball.color_name or ""
        for key in ["黄", "绿", "棕", "蓝", "粉", "黑", "红"]:
            if key in color_name:
                return key
        return "未知"
    
    def _log_event(self, event: Dict[str, Any]):
        """记录事件"""
        self.events.append(event)
    
    def get_summary(self) -> Dict[str, Any]:
        """获取比赛摘要"""
        return {
            "phase": self.phase.name,
            "player_a_score": self.player_a_score,
            "player_b_score": self.player_b_score,
            "current_player": self.current_player,
            "reds_remaining": self.reds_on_table,
            "colors_on_table": sorted(list(self.colors_on_table)),
            "break_score": self.break_score,
            "foul_count": self.foul_count,
            "total_events": len(self.events),
            "recent_events": self.events[-10:] if self.events else [],
        }
    
    def to_display_text(self) -> List[str]:
        """生成显示用的状态文本"""
        lines = []
        lines.append(f"阶段: {self._phase_display()}")
        lines.append(f"选手A: {self.player_a_score}分 | 选手B: {self.player_b_score}分")
        lines.append(f"当前击球: 选手{self.current_player}")
        if self.break_score > 0:
            lines.append(f"单杆得分: {self.break_score}")
        lines.append(f"剩余红球: {self.reds_on_table}")
        if self.phase == GamePhase.COLORS_CLEARANCE:
            expected = self._get_expected_clearance_color()
            lines.append(f"清彩阶段 → 应击: {expected}球" if expected else "清彩完成!")
        return lines
    
    def _phase_display(self) -> str:
        """阶段的中文显示"""
        mapping = {
            GamePhase.BREAK_OFF: "开球",
            GamePhase.RED_ON: "击打红球",
            GamePhase.COLOR_ON: "击打彩球",
            GamePhase.COLORS_CLEARANCE: "清彩阶段",
            GamePhase.FRAME_OVER: "本局结束",
        }
        return mapping.get(self.phase, str(self.phase))


# ============================================================
# 球体追踪器 —— 匈牙利匹配 + 卡尔曼滤波 + 袋口检测
# ============================================================

class BallTracker:
    """
    逐帧追踪每颗球的位置。
    
    追踪策略（匈牙利匹配 + 卡尔曼滤波）：
    1. 用卡尔曼滤波预测每颗球的下一帧位置
    2. 对新帧做快速球检测（HSV + HoughCircles 辅助）
    3. 匈牙利算法将检测到的球与追踪的球进行最优匹配
    4. 未匹配的追踪球用卡尔曼预测位置（丢失计数递增）
    5. 丢失过久且在袋口附近 → 标记进袋
    
    优势：
    - 匈牙利匹配比纯光流更鲁棒（不怕快速移动和遮挡）
    - 卡尔曼滤波提供平滑的运动预测
    - 丢失恢复机制处理短暂遮挡
    """

    def __init__(self, ball_detector: BallDetector):
        self.ball_detector = ball_detector

        # 卡尔曼滤波器（每颗球一个）
        self._kalman_filters: Dict[int, cv2.KalmanFilter] = {}

        # 追踪状态
        self._tracked_balls: Dict[int, SnookerBall] = {}        # id → SnookerBall
        self._lost_count: Dict[int, int] = {}                   # id → 连续丢失帧数
        self._max_lost_frames = 10
        self._pocketed_this_session: Set[int] = set()           # 已确认进袋的球ID

    def reset(self, balls: List[SnookerBall], frame: np.ndarray):
        """重置追踪器（用于初始化或重追踪）"""
        self._tracked_balls = {}
        self._lost_count = {}
        self._kalman_filters = {}
        self._pocketed_this_session = set()

        for b in balls:
            self._tracked_balls[b.id] = b
            self._lost_count[b.id] = 0
            self._create_kalman(b)

    def track(self, frame: np.ndarray, table_info: TableInfo,
              pockets: List[Pocket], frame_idx: int) -> List[SnookerBall]:
        """
        追踪当前帧中所有活跃球的位置
        
        返回：更新后的 SnookerBall 列表（含位置和状态）
        """
        # 获取活跃球
        active_ids = [bid for bid, b in self._tracked_balls.items() if b.is_active]

        if not active_ids:
            return list(self._tracked_balls.values())

        # === 第 1 步：卡尔曼预测每颗活跃球的下一帧位置 ===
        predicted_positions = {}
        for bid in active_ids:
            pred = self._kalman_predict(bid)
            if pred is not None:
                predicted_positions[bid] = pred
            else:
                # 无法预测，用上一帧位置
                b = self._tracked_balls[bid]
                predicted_positions[bid] = (b.x, b.y)

        # === 第 2 步：快速球检测（当前帧） ===
        detected_balls = self._quick_detect(frame, table_info, pockets)

        # === 第 3 步：匈牙利匹配 ===
        matched, unmatched_detections = self._hungarian_match(
            predicted_positions, detected_balls, active_ids
        )

        # === 第 3.5 步：检测后重叠检查 ===
        # 如果 color 检测和 red 检测在同一位置附近（<30px），
        # 且两者都被匹配了，则取消 red 的匹配（red追踪用卡尔曼预测）
        color_matched = {}  # det_idx -> bid (color)
        red_matched = {}    # det_idx -> bid (red)
        for bid, det_idx in matched.items():
            det = detected_balls[det_idx]
            if det[5] == "color":
                color_matched[det_idx] = (bid, det)
            elif det[5] == "red":
                red_matched[det_idx] = (bid, det)
        
        for r_det_idx, (r_bid, r_det) in list(red_matched.items()):
            rx, ry, rr = r_det[0], r_det[1], r_det[2]
            for c_det_idx, (c_bid, c_det) in color_matched.items():
                cx, cy, cr = c_det[0], c_det[1], c_det[2]
                dist = np.sqrt((rx - cx)**2 + (ry - cy)**2)
                # 同一位置：取消红球匹配
                if dist < max(rr + cr + 5, 30.0):
                    del matched[r_bid]
                    unmatched_detections.append(r_det_idx)
                    break  # 这个红球已处理

        # === 第 4 步：更新匹配的球位置 ===
        for bid, det_idx in matched.items():
            det = detected_balls[det_idx]
            self._update_ball_position(bid, det[0], det[1])
            self._kalman_correct(bid, det[0], det[1])
            self._lost_count[bid] = 0

        # === 第 5 步：处理未匹配的追踪球 ===
        for bid in active_ids:
            if bid in matched:
                continue
            # 未匹配 → 用卡尔曼预测位置 + 丢失计数递增
            pred = predicted_positions.get(bid)
            if pred:
                self._update_ball_position(bid, pred[0], pred[1])
            self._lost_count[bid] = self._lost_count.get(bid, 0) + 1
            
            # 快速进袋判定：丢失超过 5 帧且球不在台面内，直接标记进袋
            b = self._tracked_balls[bid]
            if self._lost_count[bid] > 5:
                # 检查球是否在桌面外（可能在袋口区域）
                in_table = False
                if table_info.table_corners and len(table_info.table_corners) >= 4:
                    corners = np.array(table_info.table_corners, dtype=np.int32)
                    in_table = cv2.pointPolygonTest(corners, (b.x, b.y), False) >= -20
                if not in_table:
                    b.is_active = False
                    b.pocketed_frame = frame_idx
                    b.confidence = 0.0
                    self._pocketed_this_session.add(bid)
                    print(f"  [进袋] {b.snooker_label} 在帧 #{frame_idx} 进袋(桌面外, lost={self._lost_count[bid]})")

        # === 第 6 步：进袋检测 ===
        self._detect_pocketed(pockets, frame_idx)

        # === 第 7 步：丢失恢复 ===
        severely_lost = sum(1 for bid in active_ids
                           if self._lost_count.get(bid, 0) > self._max_lost_frames)
        if severely_lost > len(active_ids) * 0.3:
            self._recover_lost_balls(frame, table_info, pockets)

        return [b for b in self._tracked_balls.values()]

    def _quick_detect(self, frame: np.ndarray, table_info: TableInfo,
                      pockets: List[Pocket]) -> List[Tuple[float, float, float, str, str, str]]:
        """
        快速球检测（增强版：HSV轮廓 + HoughCircles + 边缘梯度）
        返回: [(x, y, radius, color_name, color_hex, ball_type), ...]
        """
        # 降分辨率加速
        h_orig, w_orig = frame.shape[:2]
        scale = 1.0
        if max(h_orig, w_orig) > 960:
            scale = 960.0 / max(h_orig, w_orig)
            new_w = int(w_orig * scale)
            new_h = int(h_orig * scale)
            small_frame = cv2.resize(frame, (new_w, new_h))
        else:
            small_frame = frame.copy()

        # 使用增强帧做检测
        enhanced = self.ball_detector._preprocess_frame(small_frame)
        hsv = cv2.cvtColor(enhanced, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(enhanced, cv2.COLOR_BGR2GRAY)
        table_mask = self.ball_detector._create_table_mask(enhanced, table_info)

        # ★ 光照评估
        table_px = hsv[table_mask > 0] if table_mask is not None and cv2.countNonZero(table_mask) > 100 else None
        is_dark = False
        if table_px is not None and len(table_px) > 100:
            is_dark = np.median(table_px[:, 2]) < 95

        all_positions_map = {}  # pos_key -> (candidate, priority_score)

        # === 1. HSV 颜色分割（主检测手段） ===
        color_ranges = self.ball_detector.SNOOKER_COLOR_RANGES
        for lower, upper, color_name, color_hex, ball_type in color_ranges:
            adj_lower, adj_upper = self.ball_detector._get_adjusted_range(lower, upper)
            color_mask = cv2.inRange(hsv, adj_lower, adj_upper)
            color_mask = cv2.bitwise_and(color_mask, color_mask, mask=table_mask)

            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
            color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_OPEN, kernel, iterations=1)
            # ★ 暗光场景也做闭运算（填充球面空洞）
            if is_dark:
                color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_CLOSE, kernel, iterations=1)

            contours, _ = cv2.findContours(color_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            min_area = max(15, int(60 * scale * scale)) if is_dark else max(20, int(80 * scale * scale))
            min_radius = 4 if is_dark else 6
            circ_threshold = 0.45 if is_dark else 0.55

            for cnt in contours:
                area = cv2.contourArea(cnt)
                if area < min_area:
                    continue
                (x, y), radius = cv2.minEnclosingCircle(cnt)
                radius = int(radius)
                if radius < min_radius or radius > 35:
                    continue
                perimeter = cv2.arcLength(cnt, True) + 1e-6
                circularity = 4 * np.pi * area / (perimeter * perimeter)
                if circularity < circ_threshold:
                    continue
                # 宽高比
                rect = cv2.minAreaRect(cnt)
                w_rect, h_rect = rect[1]
                if min(w_rect, h_rect) < 1:
                    continue
                aspect_threshold = 2.8 if is_dark else 2.5
                if max(w_rect, h_rect) / min(w_rect, h_rect) > aspect_threshold:
                    continue

                pos_key = (int(x) // 3, int(y) // 3)
                priority = {"color": 3, "cue": 2, "red": 1}.get(ball_type, 0)
                
                if pos_key in all_positions_map:
                    if priority <= all_positions_map[pos_key][1]:
                        continue
                
                orig_x = x / scale
                orig_y = y / scale
                orig_r = radius / scale
                all_positions_map[pos_key] = (
                    (orig_x, orig_y, orig_r, color_name, color_hex, ball_type), priority
                )

        # === 2. HoughCircles 补充检测 ===
        # ★ 暗光场景使用多组参数
        hough_configs = [
            (1.2, 16, 35, 16, 6, 35),   # 标准
        ]
        if is_dark:
            hough_configs.append((1.2, 12, 30, 12, 4, 35))   # 暗光宽松
        
        for dp, mdist, p1, p2, mr, xr in hough_configs:
            circles = cv2.HoughCircles(
                gray, cv2.HOUGH_GRADIENT, dp=dp, minDist=mdist,
                param1=p1, param2=p2, minRadius=mr, maxRadius=xr
            )
            if circles is None:
                continue
            for cx, cy, cr in circles[0]:
                if cr < mr or cr > xr:
                    continue
                if pockets:
                    near_pocket = any(
                        np.sqrt((cx - p.x*scale)**2 + (cy - p.y*scale)**2) < p.radius*scale*2.0
                        for p in pockets
                    )
                    if near_pocket:
                        continue
                
                pos_key = (int(cx) // 3, int(cy) // 3)
                if pos_key in all_positions_map:
                    continue  # 不覆盖 HSV 检测结果
                
                orig_x = cx / scale
                orig_y = cy / scale
                orig_r = cr / scale
                
                # ★ 快速 BGR 分类
                hough_type = self._quick_bgr_classify(small_frame, int(cx), int(cy), int(cr))
                cn = "红球" if hough_type == "red" else "待识别"
                ch = "#D03030" if hough_type == "red" else "#888888"
                bt = hough_type
                
                all_positions_map[pos_key] = (
                    (orig_x, orig_y, orig_r, cn, ch, bt), 1  # 低优先级
                )

        # === 3. ★ 暗光边缘增强检测 ===
        if is_dark:
            gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
            grad_mag = np.sqrt(gx**2 + gy**2)
            grad_mag = np.clip(grad_mag, 0, 255).astype(np.uint8)
            _, edge_mask = cv2.threshold(grad_mag, 15, 255, cv2.THRESH_BINARY)
            if table_mask is not None:
                edge_mask = cv2.bitwise_and(edge_mask, edge_mask, mask=table_mask)
            
            kernel_e = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2, 2))
            edge_mask = cv2.morphologyEx(edge_mask, cv2.MORPH_CLOSE, kernel_e, iterations=1)
            
            edge_contours, _ = cv2.findContours(edge_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for cnt in edge_contours:
                area = cv2.contourArea(cnt)
                if area < 30 * scale * scale:
                    continue
                (x, y), radius = cv2.minEnclosingCircle(cnt)
                radius = int(radius)
                if radius < 5 or radius > 30:
                    continue
                perimeter = cv2.arcLength(cnt, True) + 1e-6
                circularity = 4 * np.pi * area / (perimeter * perimeter)
                if circularity < 0.35:
                    continue
                
                pos_key = (int(x) // 3, int(y) // 3)
                if pos_key in all_positions_map:
                    continue
                
                orig_x = x / scale
                orig_y = y / scale
                orig_r = radius / scale
                
                hough_type = self._quick_bgr_classify(small_frame, int(x), int(y), int(radius))
                cn = "红球" if hough_type == "red" else "待识别"
                ch = "#D03030" if hough_type == "red" else "#888888"
                
                all_positions_map[pos_key] = (
                    (orig_x, orig_y, orig_r, cn, ch, hough_type), 1
                )

        all_candidates = [v[0] for v in all_positions_map.values()]

        # === 二次去重 ===
        filtered = []
        used = [False] * len(all_candidates)
        for i, c1 in enumerate(all_candidates):
            if used[i]:
                continue
            best = c1
            best_priority = all_positions_map.get(
                (int(c1[0] / scale) // 3, int(c1[1] / scale) // 3), (c1, 0)
            )[1]
            for j, c2 in enumerate(all_candidates):
                if i == j or used[j]:
                    continue
                dist = np.sqrt((c1[0] - c2[0])**2 + (c1[1] - c2[1])**2)
                if dist < 25:
                    used[j] = True
                    prio_j = all_positions_map.get(
                        (int(c2[0] / scale) // 3, int(c2[1] / scale) // 3), (c2, 0)
                    )[1]
                    if prio_j > best_priority:
                        best = c2
                        best_priority = prio_j
            used[i] = True
            filtered.append(best)

        # === BGR 验证（粉球/红球区分，同原逻辑） ===
        return self._verify_detections_bgr(filtered, small_frame, scale)
    
    def _quick_bgr_classify(self, frame: np.ndarray, cx: int, cy: int, radius: int) -> str:
        """快速 BGR 通道分类（用于 HoughCircles 结果）"""
        h, w = frame.shape[:2]
        r = max(radius, 3)
        y1, y2 = max(0, cy - r), min(h, cy + r)
        x1, x2 = max(0, cx - r), min(w, cx + r)
        if y2 <= y1 or x2 <= x1:
            return "red"
        
        roi = frame[y1:y2, x1:x2]
        if roi.size == 0:
            return "red"
        
        # 取内60%区域
        roi_h, roi_w = roi.shape[:2]
        cy_r, cx_r = roi_h // 2, roi_w // 2
        yy, xx = np.ogrid[:roi_h, :roi_w]
        inner = np.sqrt((xx - cx_r)**2 + (yy - cy_r)**2) <= r * 0.55
        
        if not np.any(inner):
            return "red"
        
        inner_bgr = roi[inner]
        med_b = np.median(inner_bgr[:, 0])
        med_g = np.median(inner_bgr[:, 1])
        med_r = np.median(inner_bgr[:, 2])
        
        total = med_r + med_g + med_b + 1e-6
        if total / 3 < 50:
            # 极暗 → 可能是黑球或暗红球
            if abs(med_r - med_g) < 8 and abs(med_g - med_b) < 8:
                return "color"  # 黑球
            return "red"
        
        # 均衡高亮 → 白球
        max_rgb = max(med_r, med_g, med_b)
        min_rgb = min(med_r, med_g, med_b)
        if max_rgb > 130 and (max_rgb - min_rgb) / max(max_rgb, 1) < 0.18:
            return "cue"
        
        # 各颜色通道判断
        if med_b > med_r * 1.10 and med_b > med_g * 1.04:
            return "color"  # 蓝球
        if med_g > med_r * 1.08 and med_g > med_b * 1.05:
            return "color"  # 绿球
        if abs(med_r - med_g) < 0.20 * max(med_r, med_g, 1) and med_r > med_b * 1.15:
            return "color"  # 黄球
        if med_r > med_g * 1.10 and med_r > med_b * 1.10:
            return "red"    # 红球
        
        return "red"  # 默认红球
    
    def _verify_detections_bgr(self, filtered: List, small_frame: np.ndarray, scale: float
                               ) -> List[Tuple[float, float, float, str, str, str]]:
        """BGR 两阶段验证（粉球/红球区分）"""
        # 阶段1：BGR分析
        bgr_results = []
        pink_confirmed = []
        
        for cand in filtered:
            orig_x, orig_y, orig_r, color_name, color_hex, ball_type = cand
            needs_v = (color_name in ("粉球", "红球") or ball_type in ("color", "red"))
            if not needs_v:
                bgr_results.append((cand, "no_bgr", None))
                continue
            
            x_s, y_s, r_s = int(orig_x / scale), int(orig_y / scale), int(orig_r / scale)
            y1 = max(0, y_s - r_s); y2 = min(small_frame.shape[0], y_s + r_s)
            x1 = max(0, x_s - r_s); x2 = min(small_frame.shape[1], x_s + r_s)
            
            verdict = "keep_as_is"
            corrected = None
            
            if y2 > y1 and x2 > x1:
                roi = small_frame[y1:y2, x1:x2]
                if roi.size > 0:
                    h_r, w_r = roi.shape[:2]
                    cy_r, cx_r = h_r // 2, w_r // 2
                    yy, xx = np.ogrid[:h_r, :w_r]
                    inner_mask = np.sqrt((xx - cx_r)**2 + (yy - cy_r)**2) <= r_s * 0.55
                    if np.any(inner_mask):
                        inner_bgr = roi[inner_mask]
                        med_b = np.median(inner_bgr[:, 0])
                        med_g = np.median(inner_bgr[:, 1])
                        med_r = np.median(inner_bgr[:, 2])
                        
                        if med_r > 0:
                            rg = med_r / max(med_g, 1)
                            rb = med_r / max(med_b, 1)
                            bg = med_b / max(med_g, 1)
                            
                            is_pink = (rg > 1.06 and bg > 0.92 and 0.75 < rb < 1.70)
                            is_pink_strong = (rg > 1.08 and bg > 1.02 and 0.82 < rb < 1.65)
                            is_red = (rg > 1.30 and rb > 1.70 and bg < 0.92)
                            is_red_weak = (rg > 1.45 and rb > 1.90 and bg < 0.96)
                            
                            if is_pink or is_pink_strong:
                                pink_confirmed.append((orig_x, orig_y, orig_r))
                                if ball_type == "red":
                                    verdict = "keep_as_pink"
                                    corrected = (orig_x, orig_y, orig_r, "粉球", "#E080B0", "color")
                            elif is_red or is_red_weak:
                                if ball_type == "color":
                                    verdict = "discard"
                            elif ball_type == "color" and color_name == "粉球":
                                if not (rg > 1.30 and rb > 1.5):
                                    pink_confirmed.append((orig_x, orig_y, orig_r))
                                else:
                                    verdict = "discard"
                            elif ball_type == "red" and bg > 0.92 and rg > 1.06:
                                verdict = "discard"
                            elif ball_type == "red" and rg < 1.30 and rb < 1.70:
                                verdict = "discard"
            
            bgr_results.append(((orig_x, orig_y, orig_r, color_name, color_hex, ball_type), verdict, corrected))
        
        # 阶段2：基于粉球位置排除红球 + 构建结果
        verified = []
        for cand, verdict, corrected in bgr_results:
            if verdict == "discard":
                continue
            if verdict == "keep_as_pink":
                verified.append(corrected)
                continue
            if verdict == "no_bgr":
                verified.append(cand)
                continue
            
            if cand[5] == "red":
                near_pink = False
                for cpx, cpy, cpr in pink_confirmed:
                    if np.sqrt((cand[0]-cpx)**2 + (cand[1]-cpy)**2) < max((cand[2]+cpr)*1.2, 30.0):
                        near_pink = True
                        break
                if near_pink:
                    continue
            verified.append(cand)
        
        # 最终去重
        color_positions = [(c[0], c[1], c[2]) for c in verified if c[5] == "color"]
        stage1 = []
        for c in verified:
            if c[5] == "red":
                near_color = any(
                    np.sqrt((c[0]-cpx)**2 + (c[1]-cpy)**2) < max(c[2]+cpr+5, 35.0)
                    for cpx, cpy, cpr in color_positions
                )
                if near_color:
                    continue
            stage1.append(c)
        
        final_verified = []
        used_final = [False] * len(stage1)
        for i, c1 in enumerate(stage1):
            if used_final[i]:
                continue
            best = c1
            best_type = c1[5]
            for j, c2 in enumerate(stage1):
                if i == j or used_final[j]:
                    continue
                dist = np.sqrt((c1[0]-c2[0])**2 + (c1[1]-c2[1])**2)
                if dist < max((c1[2]+c2[2])*1.2, 25.0):
                    used_final[j] = True
                    if c2[5] == "color" and best_type == "red":
                        best = c2
                        best_type = "color"
            used_final[i] = True
            final_verified.append(best)
        
        return final_verified

    def _hungarian_match(self, predicted_positions: Dict[int, Tuple[float, float]],
                          detections: List[Tuple], active_ids: List[int]
                          ) -> Tuple[Dict[int, int], List[int]]:
        """
        匈牙利算法匹配预测位置和检测结果（带颜色类型约束）
        
        参数:
          predicted_positions: {track_id: (x, y)}
          detections: [(x, y, radius, color_name, color_hex, ball_type), ...]
          active_ids: 活跃球ID列表
        
        返回:
          matched: {track_id: detection_index}
          unmatched_detections: [detection_index, ...]
        """
        matched = {}
        unmatched_detections = list(range(len(detections)))

        if not detections or not predicted_positions:
            return matched, unmatched_detections

        valid_ids = [bid for bid in active_ids if bid in predicted_positions]
        if not valid_ids:
            return matched, unmatched_detections

        # 将追踪球和检测按类型分组
        track_reds = [bid for bid in valid_ids if self._tracked_balls[bid].ball_type == "red"]
        track_colors = [bid for bid in valid_ids if self._tracked_balls[bid].ball_type == "color"]
        track_cue = [bid for bid in valid_ids if self._tracked_balls[bid].ball_type == "cue"]

        det_reds = [(j, d) for j, d in enumerate(detections) if d[5] == "red"]
        det_colors = [(j, d) for j, d in enumerate(detections) if d[5] == "color"]
        det_cue = [(j, d) for j, d in enumerate(detections) if d[5] == "cue"]

        # 分类型匹配：红球→红球检测，彩球→彩球检测，母球→母球检测
        # 这样避免跨类型错误匹配
        def _match_group(track_ids, det_list):
            if not track_ids or not det_list:
                return {}
            n_t = len(track_ids)
            n_d = len(det_list)
            cost = np.full((n_t, n_d), 1e6, dtype=np.float64)
            max_dist = 80.0  # 收紧最大匹配距离

            for i, bid in enumerate(track_ids):
                px, py = predicted_positions.get(bid, (0, 0))
                b = self._tracked_balls[bid]
                for k, (det_j, det) in enumerate(det_list):
                    dx, dy = det[0], det[1]
                    dist = np.sqrt((px - dx) ** 2 + (py - dy) ** 2)
                    if dist > max_dist:
                        continue
                    cost[i, k] = dist + abs(b.radius - det[2]) * 3.0  # 加大半径惩罚

            result = {}
            if HAS_SCIPY:
                row_ind, col_ind = linear_sum_assignment(cost)
                for i, k in zip(row_ind, col_ind):
                    if cost[i, k] < 1e6:
                        result[track_ids[i]] = det_list[k][0]
            else:
                used = set()
                for i, bid in enumerate(track_ids):
                    best_k, best_cost = -1, 1e6
                    for k in range(n_d):
                        if k in used:
                            continue
                        if cost[i, k] < best_cost:
                            best_cost = cost[i, k]
                            best_k = k
                    if best_k >= 0 and best_cost < 1e6:
                        result[bid] = det_list[best_k][0]
                        used.add(best_k)
            return result

        # 分别匹配各类型
        matched_reds = _match_group(track_reds, det_reds)
        matched_colors = _match_group(track_colors, det_colors)
        matched_cue = _match_group(track_cue, det_cue)

        matched = {}
        matched.update(matched_reds)
        matched.update(matched_colors)
        matched.update(matched_cue)

        # 更新未匹配检测列表
        matched_det_indices = set(matched.values())
        unmatched_detections = [j for j in range(len(detections)) if j not in matched_det_indices]

        return matched, unmatched_detections

    def _update_ball_position(self, ball_id: int, x: float, y: float):
        """更新球的位置（带适度平滑，避免抖动但不过度滞后）"""
        if ball_id in self._tracked_balls:
            b = self._tracked_balls[ball_id]
            # 平滑系数：0.35 表示 65% 新值 + 35% 旧值，响应更快
            alpha = 0.35
            b.x = alpha * b.x + (1 - alpha) * x
            b.y = alpha * b.y + (1 - alpha) * y
            b.track_history.append((b.x, b.y))
            if len(b.track_history) > 30:
                b.track_history.pop(0)

    def _detect_pocketed(self, pockets: List[Pocket], frame_idx: int):
        """
        检测球是否进袋
        
        策略：
        1. 球丢失超过 2 帧 + 最近历史位置在袋口附近 → 进袋
        2. 球丢失超过 5 帧 + 历史中曾经过袋口 → 进袋（卡尔曼可能已偏航）
        """
        for bid, b in self._tracked_balls.items():
            if not b.is_active:
                continue
            lost = self._lost_count.get(bid, 0)
            if lost < 2:
                continue

            # 收集所有候选位置：track_history + 当前位置
            check_positions = []
            if b.track_history:
                recent = b.track_history[-8:]  # 最近 8 帧
                check_positions.extend(recent)
            check_positions.append((b.x, b.y))

            # 检查是否有位置在袋口范围内
            for p in pockets:
                pocket_zone = p.radius * 2.5
                # 策略1：lost >= 2，近距检查
                if 2 <= lost <= 5:
                    for cx, cy in check_positions[-4:]:  # 只看最近 4 个位置
                        if np.sqrt((cx - p.x)**2 + (cy - p.y)**2) < pocket_zone:
                            b.is_active = False
                            b.pocketed_frame = frame_idx
                            b.confidence = 0.0
                            self._pocketed_this_session.add(bid)
                            print(f"  [进袋] {b.snooker_label} 帧#{frame_idx} P{p.pocket_id} (lost={lost})")
                            break  # 跳出袋口循环
                
                # 策略2：lost > 5，放宽条件检查更多历史
                elif lost > 5:
                    for cx, cy in check_positions:
                        if np.sqrt((cx - p.x)**2 + (cy - p.y)**2) < pocket_zone:
                            b.is_active = False
                            b.pocketed_frame = frame_idx
                            b.confidence = 0.0
                            self._pocketed_this_session.add(bid)
                            print(f"  [进袋] {b.snooker_label} 帧#{frame_idx} P{p.pocket_id} (lost={lost}, history)")
                            break

    def _recover_lost_balls(self, frame: np.ndarray, table_info: TableInfo,
                             pockets: List[Pocket]):
        """
        丢失恢复：用颜色识别重新定位球 + 彩球放回检测
        
        斯诺克规则：彩球进袋后会被放回原位（respot）。
        当检测到已进袋的彩球重新出现在桌面时，重新激活该球。
        """
        print("  [恢复] 追踪大面积丢失，触发颜色识别恢复...")
        raw_balls = self.ball_detector.detect(frame, table_info)

        # === 匹配已追踪的活跃球 ===
        for b in self._tracked_balls.values():
            if not b.is_active:
                continue
            if self._lost_count.get(b.id, 0) <= self._max_lost_frames:
                continue  # 未丢失足够久

            # 在检测结果中找最近的同类球
            best_match = None
            best_dist = float('inf')
            for rb in raw_balls:
                if rb.ball_type == b.ball_type:
                    dist = np.sqrt((rb.x - b.x)**2 + (rb.y - b.y)**2)
                    if dist < best_dist and dist < 80:  # 80像素内
                        best_dist = dist
                        best_match = rb

            if best_match:
                self._update_ball_position(b.id, best_match.x, best_match.y)
                self._lost_count[b.id] = 0
                b.confidence = 0.7  # 恢复后置信度降低

        # === 彩球放回检测（respot） ===
        # 已进袋的彩球可能被裁判放回原位
        pocketed_colors = [
            b for b in self._tracked_balls.values()
            if not b.is_active and b.ball_type == "color"
        ]
        if pocketed_colors:
            for pb in pocketed_colors:
                # 在检测结果中找同色球
                for rb in raw_balls:
                    # 用精细颜色猜测验证
                    guessed = self.ball_detector._refine_ball_color(
                        frame, int(rb.x), int(rb.y), int(rb.radius),
                        rb.color_name, rb.ball_type
                    )
                    # 检查颜色是否与已进袋彩球匹配
                    pb_short = self._get_color_short_for_ball(pb)
                    rb_short = self._get_color_name_short(guessed[0] if guessed else rb.color_name)
                    
                    if pb_short and pb_short == rb_short:
                        # 颜色匹配，可能是放回的球
                        # 检查位置是否接近原始位置（放回原位 ± 较大容差）
                        orig_x, orig_y = pb.track_history[0] if pb.track_history else (pb.x, pb.y)
                        dist_from_origin = np.sqrt((rb.x - orig_x)**2 + (rb.y - orig_y)**2)
                        if dist_from_origin < 120:  # 120像素内认为是放回原位
                            pb.is_active = True
                            pb.x, pb.y = rb.x, rb.y
                            pb.confidence = 0.85
                            pb.pocketed_frame = -1
                            pb.track_history = [(rb.x, rb.y)]
                            self._lost_count[pb.id] = 0
                            self._prev_points[pb.id] = (rb.x, rb.y)
                            self._create_kalman(pb)
                            print(f"  [放回] {pb.snooker_label} 已放回桌面! ({rb.x:.0f}, {rb.y:.0f})")
                            break

    def _get_color_short_for_ball(self, ball) -> str:
        """从 SnookerBall 提取颜色简称"""
        label = ball.snooker_label or ""
        for key in ["黄", "绿", "棕", "蓝", "粉", "黑"]:
            if key in label:
                return key
        return ""

    def _get_color_name_short(self, color_name: str) -> str:
        """从颜色名称提取简称"""
        if not color_name:
            return ""
        for key in ["黄", "绿", "棕", "蓝", "粉", "黑"]:
            if key in color_name:
                return key
        return ""

    # === 卡尔曼滤波器 ===

    def _create_kalman(self, ball: SnookerBall):
        """为球创建卡尔曼滤波器"""
        kf = cv2.KalmanFilter(4, 2)
        # 状态: [x, y, vx, vy]
        # 测量: [x, y]
        kf.transitionMatrix = np.array([
            [1, 0, 1, 0],
            [0, 1, 0, 1],
            [0, 0, 1, 0],
            [0, 0, 0, 1]
        ], dtype=np.float32)
        kf.measurementMatrix = np.array([
            [1, 0, 0, 0],
            [0, 1, 0, 0]
        ], dtype=np.float32)
        kf.processNoiseCov = np.eye(4, dtype=np.float32) * 0.03
        kf.measurementNoiseCov = np.eye(2, dtype=np.float32) * 1.0
        kf.errorCovPost = np.eye(4, dtype=np.float32)
        kf.statePost = np.array([ball.x, ball.y, 0, 0], dtype=np.float32)

        self._kalman_filters[ball.id] = kf

    def _kalman_predict(self, ball_id: int) -> Optional[Tuple[float, float]]:
        """卡尔曼预测下一步位置"""
        kf = self._kalman_filters.get(ball_id)
        if kf is None:
            return None
        try:
            predicted = kf.predict()
            return (float(predicted[0]), float(predicted[1]))
        except Exception:
            return None

    def _kalman_correct(self, ball_id: int, x: float, y: float):
        """用观测值校正卡尔曼滤波器"""
        kf = self._kalman_filters.get(ball_id)
        if kf is None:
            return
        try:
            measurement = np.array([x, y], dtype=np.float32)
            kf.correct(measurement)
        except Exception:
            pass


# ============================================================
# 斯诺克追踪可视化器
# ============================================================

class SnookerVisualizer(Visualizer):
    """
    斯诺克专用可视化器
    - 红球显示编号 R1~R15
    - 彩球显示分值和颜色
    - 母球特殊标注
    - 进袋球用虚线显示最后位置
    """

    # 斯诺克球的专用颜色 (BGR)
    SNOOKER_BGR = {
        "cue": (255, 255, 255),
        "red": (0, 0, 255),
        "yellow": (0, 255, 255),
        "green": (0, 200, 0),
        "brown": (42, 69, 139),
        "blue": (255, 150, 0),
        "pink": (180, 80, 224),
        "black": (40, 40, 40),
    }

    def draw_snooker(self, frame: np.ndarray, balls: List[SnookerBall],
                     pockets: List[Pocket], table_info: TableInfo,
                     frame_idx: int = 0) -> np.ndarray:
        """绘制斯诺克追踪结果"""
        vis = frame.copy()

        # 1. 桌面边框
        if len(table_info.table_corners) >= 4:
            pts = np.array(table_info.table_corners, dtype=np.int32)
            cv2.polylines(vis, [pts], True, (0, 255, 255), 2)

        # 2. 袋口
        for p in pockets:
            cv2.circle(vis, (int(p.x), int(p.y)), int(p.radius),
                       (255, 100, 0), 2)
            cv2.circle(vis, (int(p.x), int(p.y)), 3, (0, 100, 255), -1)

        # 3. 绘制球体
        for b in balls:
            bgr_color = self._get_snooker_bgr(b)

            if b.is_active:
                # 活跃球：实心圆 + 边框
                cv2.circle(vis, (int(b.x), int(b.y)), int(b.radius),
                           bgr_color, 2)
                cv2.circle(vis, (int(b.x), int(b.y)),
                           max(2, int(b.radius * 0.3)), bgr_color, -1)
            else:
                # 进袋球：虚线显示最后位置
                cv2.circle(vis, (int(b.x), int(b.y)), int(b.radius),
                           (128, 128, 128), 1)
                cv2.line(vis, (int(b.x - b.radius), int(b.y)),
                         (int(b.x + b.radius), int(b.y)), (128, 128, 128), 1)
                cv2.line(vis, (int(b.x), int(b.y - b.radius)),
                         (int(b.x), int(b.y + b.radius)), (128, 128, 128), 1)

            # 标注文字
            label = b.snooker_label
            if not b.is_active:
                label = f"({label})"  # 进袋用括号

            label_img = self._render_chinese_text_cached(label, bgr_color)
            if label_img is not None:
                lh, lw = label_img.shape[:2]
                lx = int(b.x) + int(b.radius) + 4
                ly = int(b.y) - lh // 2
                lx = min(lx, vis.shape[1] - lw - 2)
                ly = max(ly, 2)
                ly = min(ly, vis.shape[0] - lh - 2)
                if label_img.shape[2] == 4:
                    alpha = label_img[:, :, 3:4] / 255.0
                    roi = vis[ly:ly + lh, lx:lx + lw]
                    vis[ly:ly + lh, lx:lx + lw] = (
                        alpha * label_img[:, :, :3] + (1 - alpha) * roi
                    ).astype(np.uint8)
                else:
                    vis[ly:ly + lh, lx:lx + lw] = label_img[:, :, :3]

            # 轨迹线已禁用（不绘制）

        # 4. 信息叠加
        active_count = sum(1 for b in balls if b.is_active)
        red_active = sum(1 for b in balls if b.ball_type == "red" and b.is_active)
        color_active = sum(1 for b in balls if b.ball_type == "color" and b.is_active)
        pocketed = sum(1 for b in balls if not b.is_active)

        cv2.putText(vis, f"Snooker | Frame: {frame_idx}", (10, 28),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        cv2.putText(vis, f"Active: {active_count} (红:{red_active} 彩:{color_active})",
                   (10, 52), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 0), 1)
        if pocketed > 0:
            cv2.putText(vis, f"Pocketed: {pocketed}", (10, 72),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1)

        return vis

    def draw_snooker_with_rules(self, frame: np.ndarray, balls: List[SnookerBall],
                                 pockets: List[Pocket], table_info: TableInfo,
                                 frame_idx: int = 0,
                                 rule_info: Optional[Dict[str, Any]] = None) -> np.ndarray:
        """绘制斯诺克追踪结果（含规则引擎信息）"""
        vis = self.draw_snooker(frame, balls, pockets, table_info, frame_idx)

        if rule_info is None:
            return vis

        # 在右上角显示规则引擎状态
        y_offset = 30
        x_right = vis.shape[1] - 320

        # 半透明背景
        overlay = vis.copy()
        cv2.rectangle(overlay, (x_right - 10, 5), (vis.shape[1] - 5, 190),
                      (30, 30, 30), -1)
        vis = cv2.addWeighted(overlay, 0.6, vis, 0.4, 0)

        # 比赛阶段
        phase_map = {
            "BREAK_OFF": "开球",
            "RED_ON": "击打红球",
            "COLOR_ON": "击打彩球",
            "COLORS_CLEARANCE": "清彩阶段",
            "FRAME_OVER": "本局结束",
        }
        phase = rule_info.get("phase", "UNKNOWN")
        phase_cn = phase_map.get(phase, phase)
        cv2.putText(vis, f"阶段: {phase_cn}", (x_right, y_offset),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
        y_offset += 28

        # 比分
        cv2.putText(vis, f"选手A: {rule_info.get('player_a_score', 0)}分",
                   (x_right, y_offset), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        y_offset += 22
        cv2.putText(vis, f"选手B: {rule_info.get('player_b_score', 0)}分",
                   (x_right, y_offset), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        y_offset += 22

        # 当前击球
        current = rule_info.get("current_player", "?")
        cv2.putText(vis, f"击球: 选手{current}",
                   (x_right, y_offset), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
        y_offset += 22

        # 单杆得分
        break_score = rule_info.get("break_score", 0)
        if break_score > 0:
            cv2.putText(vis, f"单杆: {break_score}分",
                       (x_right, y_offset), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 200, 0), 1)
            y_offset += 22

        # 剩余红球
        reds = rule_info.get("reds_on_table", 0)
        cv2.putText(vis, f"剩余红球: {reds}",
                   (x_right, y_offset), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 255), 1)
        y_offset += 22

        # 清彩阶段提示
        if phase == "COLORS_CLEARANCE":
            colors_on = rule_info.get("colors_on_table", [])
            if colors_on:
                cv2.putText(vis, f"彩球: {','.join(colors_on)}",
                           (x_right, y_offset), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 200, 255), 1)

        return vis

    def _get_snooker_bgr(self, ball: SnookerBall) -> Tuple[int, int, int]:
        """根据球类型获取 BGR 颜色"""
        if ball.ball_type == "cue":
            return self.SNOOKER_BGR["cue"]
        elif ball.ball_type == "red":
            return self.SNOOKER_BGR["red"]
        elif ball.ball_type == "color":
            # 根据颜色名匹配
            color_name = ball.color_name or ""
            for key, bgr in self.SNOOKER_BGR.items():
                if key in color_name.lower():
                    return bgr
            return self.SNOOKER_BGR.get("blue", (255, 255, 255))
        return (128, 128, 128)


# ============================================================
# 斯诺克追踪主系统
# ============================================================

class SnookerTrackingSystem:
    """
    斯诺克追踪主系统（集成规则引擎）
    
    流程：
    1. 初始帧精细识别（确定所有球位置 + 红球编号）
    2. 后续帧追踪（匈牙利匹配 + 卡尔曼滤波）
    3. 规则引擎实时判定（交替击球、得分、犯规）
    4. 输出结果（JSON + 标注视频 + 规则事件日志）
    """

    def __init__(self, video_path: str, output_dir: str = "output"):
        self.video_path = video_path
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # 初始化模块
        self.table_detector = TableDetector()
        self.pocket_detector = PocketDetector()
        self.ball_detector = BallDetector(game_type="snooker")
        self.initializer = SnookerInitializer()
        self.tracker = BallTracker(self.ball_detector)
        self.visualizer = SnookerVisualizer()
        self.rule_engine = SnookerRuleEngine()  # 新增规则引擎

        # 结果存储
        self._snooker_balls: List[SnookerBall] = []
        self._frame_results: List[dict] = []
        self._rule_results: List[dict] = []  # 规则引擎事件记录

    def process(self, process_every_n_frames: int = 3,
                init_frame_offset: int = 0,
                show_preview: bool = False,
                init_frames: int = 10,
                tracking_mode: bool = True) -> List[SnookerBall]:
        """
        处理斯诺克视频
        
        参数:
          process_every_n_frames: 每 N 帧处理一次（追踪模式下可以更密集）
          init_frame_offset: 初始帧偏移（跳过多余开头帧）
          show_preview: 是否显示预览窗口
          init_frames: 记忆追踪初始化帧数（默认 10）
          tracking_mode: 是否启用记忆追踪模式（True=前N帧记忆+后续追踪）
        
        返回: 最终的 SnookerBall 列表
        """
        cap = cv2.VideoCapture(self.video_path)
        if not cap.isOpened():
            raise RuntimeError(f"无法打开视频: {self.video_path}")

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        duration = total_frames / fps if fps > 0 else 0

        mode_name = "记忆追踪" if tracking_mode else "实时识别"
        print(f"\n{'='*60}")
        print(f"  斯诺克追踪系统 ({mode_name})")
        print(f"{'='*60}")
        print(f"  视频: {Path(self.video_path).name}")
        print(f"  分辨率: {width}x{height}")
        print(f"  总帧数: {total_frames} | FPS: {fps:.2f} | 时长: {duration:.1f}s")
        print(f"  处理间隔: 每 {process_every_n_frames} 帧")
        print(f"  初始帧偏移: {init_frame_offset}")
        if tracking_mode:
            print(f"  初始化帧数: {init_frames}")
        print(f"{'='*60}\n")

        # 初始化输出视频
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out_video_path = str(self.output_dir / "snooker_tracked.mp4")
        out_writer = cv2.VideoWriter(
            out_video_path, fourcc,
            fps / process_every_n_frames,
            (width, height)
        )

        # 固定桌面/袋口
        locked_table: Optional[TableInfo] = None
        locked_pockets: Optional[List[Pocket]] = None

        # ★ 记忆追踪状态
        self._memory_locked = False       # 是否已锁定初始记忆
        self._init_frame_idx = 0          # 已累积的初始化帧计数
        self._init_accumulated_reds: List[Dict] = []  # 初始化期间累积的红球位置
        
        frame_idx = 0
        processed_count = 0
        first_frame = True

        while True:
            ret, frame = cap.read()
            if not ret:
                break

            # 跳到初始帧
            if first_frame and frame_idx < init_frame_offset:
                frame_idx += 1
                continue

            if not first_frame and frame_idx % process_every_n_frames != 0:
                frame_idx += 1
                continue

            # --- 1. 桌面检测（首帧锁定） ---
            if locked_table is not None:
                table_info = locked_table
                pockets = locked_pockets
            else:
                table_info = self.table_detector.detect(frame)
                pockets = self.pocket_detector.detect(frame, table_info)
                if len(table_info.table_corners) >= 4:
                    locked_table = table_info
                    locked_pockets = pockets
                    print(f"  [锁定] 桌面: {table_info.table_width:.0f}x{table_info.table_height:.0f}px")

            # 挂载袋口供检测器使用
            table_info.pockets = pockets

            # --- 2. 球检测/追踪 ---
            if tracking_mode:
                if not self._memory_locked:
                    # ★ 初始化阶段：多帧累积 + 投票锁定
                    self._snooker_balls = self.initializer.realtime_detect(
                        frame, table_info, pockets
                    )
                    self._accumulate_init_frame(self._snooker_balls)
                    self._init_frame_idx += 1
                    
                    if self._init_frame_idx >= init_frames:
                        self._lock_memory()
                        # 用锁定的球初始化追踪器
                        self.tracker.reset(self._snooker_balls, frame)
                        print(f"  [追踪] 已初始化追踪器，后续使用匈牙利+卡尔曼追踪")
                else:
                    # ★ 追踪阶段：匈牙利匹配 + 卡尔曼滤波
                    self._snooker_balls = self.tracker.track(
                        frame, table_info, pockets, frame_idx
                    )
            else:
                # 非追踪模式：每帧完全重新识别
                self._snooker_balls = self.initializer.realtime_detect(
                    frame, table_info, pockets
                )
            first_frame = False

            # --- 3. 规则引擎判定 ---
            rule_info = self.rule_engine.process_frame(
                self._snooker_balls, frame_idx, pockets
            )
            self._rule_results.append(rule_info)

            # 记录帧结果
            self._frame_results.append({
                "frame": frame_idx,
                "timestamp": round(frame_idx / fps, 2) if fps > 0 else 0,
                "balls": [b.to_dict() for b in self._snooker_balls],
                "active_count": sum(1 for b in self._snooker_balls if b.is_active),
                "pocketed_count": sum(1 for b in self._snooker_balls if not b.is_active),
                "rule_info": rule_info,
            })

            # --- 可视化（含规则引擎信息） ---
            vis_frame = self.visualizer.draw_snooker_with_rules(
                frame, self._snooker_balls, pockets, table_info, frame_idx, rule_info
            )
            out_writer.write(vis_frame)

            if show_preview:
                cv2.imshow("Snooker Tracker", cv2.resize(vis_frame, (960, 540)))
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break

            processed_count += 1
            if processed_count % 30 == 0:
                active = sum(1 for b in self._snooker_balls if b.is_active)
                pocketed = sum(1 for b in self._snooker_balls if not b.is_active)
                phase = "追踪" if (tracking_mode and self._memory_locked) else "初始化"
                print(f"  [{phase}] 帧 #{frame_idx}: 活跃={active} 进袋={pocketed} "
                      f"({100 * frame_idx / max(total_frames, 1):.1f}%)")

            frame_idx += 1

        cap.release()
        out_writer.release()
        if show_preview:
            cv2.destroyAllWindows()

        # 保存结果
        self._save_results(fps)
        self._save_summary()

        print(f"\n  [完成] 处理完成! 共 {processed_count} 帧")
        print(f"  初始: {len([b for b in self._snooker_balls])} 颗球")
        print(f"  最终活跃: {sum(1 for b in self._snooker_balls if b.is_active)} 颗")
        print(f"  进袋: {sum(1 for b in self._snooker_balls if not b.is_active)} 颗")
        print(f"  选手A: {self.rule_engine.player_a_score}分 | 选手B: {self.rule_engine.player_b_score}分")
        print(f"  犯规次数: {self.rule_engine.foul_count}")
        print(f"  输出视频: {out_video_path}")
        print(f"  JSON 结果: {self.output_dir / 'snooker_track_result.json'}")
        print(f"{'='*60}\n")

        return self._snooker_balls

    def _accumulate_init_frame(self, balls: List[SnookerBall]):
        """累积初始化帧的红球位置，用于后续投票锁定锚点"""
        for b in balls:
            if b.ball_type == "red" and b.is_active:
                self._init_accumulated_reds.append({
                    "x": b.x, "y": b.y, "radius": b.radius,
                    "red_number": b.red_number,
                    "snooker_label": b.snooker_label,
                })

    def _lock_memory(self):
        """
        锁定初始记忆：多帧投票确定红球锚点位置。
        
        策略：
        1. 对累积的所有红球位置做聚类（DBSCAN 或距离聚类）
        2. 每个聚类代表一颗物理红球
        3. 取聚类中心作为锚点
        4. 只保留出现帧数 >= 40% 的红球
        """
        if not self._init_accumulated_reds:
            print("  [WARN] 初始化期间未检测到红球，跳过记忆锁定")
            self._memory_locked = True
            return

        min_appearance = max(2, int(self._init_frame_idx * 0.4))
        print(f"\n  [锁定记忆] 初始化完成 ({self._init_frame_idx} 帧)")
        print(f"  [锁定记忆] 累积红球位置: {len(self._init_accumulated_reds)} 条记录")
        print(f"  [锁定记忆] 最少出现帧数阈值: {min_appearance}")

        # 简单距离聚类：将检测归为同一颗球
        # ★ 缩小聚类距离阈值从 30 → 22：1080p下密集红球间距可能仅25-30px
        # 过大的阈值会导致不同红球被合并为一个聚类，从而丢失红球
        cluster_distance = max(22, min(30, int(self._init_accumulated_reds[0].get("radius", 10)) * 2.0))
        clusters = []  # [(center_x, center_y, center_r, count, positions), ...]
        for red in self._init_accumulated_reds:
            rx, ry, rr = red["x"], red["y"], red["radius"]
            matched = False
            for i, (cx, cy, cr, cnt, positions) in enumerate(clusters):
                dist = np.sqrt((rx - cx) ** 2 + (ry - cy) ** 2)
                if dist < cluster_distance:
                    # 加入此聚类，更新中心
                    new_cnt = cnt + 1
                    new_cx = (cx * cnt + rx) / new_cnt
                    new_cy = (cy * cnt + ry) / new_cnt
                    new_cr = (cr * cnt + rr) / new_cnt
                    positions.append((rx, ry))
                    clusters[i] = (new_cx, new_cy, new_cr, new_cnt, positions)
                    matched = True
                    break
            if not matched:
                clusters.append((rx, ry, rr, 1, [(rx, ry)]))

        # 过滤：出现帧数 >= min_appearance
        valid_clusters = [(cx, cy, cr, cnt, pos) for cx, cy, cr, cnt, pos in clusters
                          if cnt >= min_appearance]
        print(f"  [锁定记忆] 聚类数: {len(clusters)}, 有效聚类(>= {min_appearance}帧): {len(valid_clusters)}")

        # 按 Y 坐标排序（从上到下），然后从左到右
        valid_clusters.sort(key=lambda c: (c[1], c[0]))

        # 设置红球锚点（最多 15 个）
        self.initializer._red_anchor_positions.clear()
        red_count = min(len(valid_clusters), 15)
        for i in range(red_count):
            cx, cy, cr, cnt, pos = valid_clusters[i]
            self.initializer._red_anchor_positions[i + 1] = (cx, cy, cr)
            print(f"    R{i+1}: ({cx:.0f}, {cy:.0f}) r={cr:.0f} 出现{cnt}帧")

        # 检查是否检测到足够红球
        if red_count < 15:
            # ★ 尝试用更宽松的聚类参数重新分析（降低 min_appearance，减小聚类距离）
            retry_min_appearance = max(2, int(self._init_frame_idx * 0.25))
            retry_cluster_distance = max(18, cluster_distance - 4)
            retry_clusters = []
            for red in self._init_accumulated_reds:
                rx, ry, rr = red["x"], red["y"], red["radius"]
                matched = False
                for i, (cx, cy, cr, cnt, positions) in enumerate(retry_clusters):
                    dist = np.sqrt((rx - cx) ** 2 + (ry - cy) ** 2)
                    if dist < retry_cluster_distance:
                        new_cnt = cnt + 1
                        new_cx = (cx * cnt + rx) / new_cnt
                        new_cy = (cy * cnt + ry) / new_cnt
                        new_cr = (cr * cnt + rr) / new_cnt
                        positions.append((rx, ry))
                        retry_clusters[i] = (new_cx, new_cy, new_cr, new_cnt, positions)
                        matched = True
                        break
                if not matched:
                    retry_clusters.append((rx, ry, rr, 1, [(rx, ry)]))
            
            retry_valid = [(cx, cy, cr, cnt, pos) for cx, cy, cr, cnt, pos in retry_clusters
                           if cnt >= retry_min_appearance]
            retry_valid.sort(key=lambda c: (c[1], c[0]))
            retry_count = min(len(retry_valid), 15)
            
            if retry_count > red_count:
                print(f"  [重试] 用更宽松参数({retry_cluster_distance}px/{retry_min_appearance}帧)重新聚类: {len(retry_clusters)} → {len(retry_valid)} 有效 → {retry_count} 红球")
                valid_clusters = retry_valid
                red_count = retry_count
                # 更新锚点
                self.initializer._red_anchor_positions.clear()
                for i in range(red_count):
                    cx, cy, cr, cnt, pos = valid_clusters[i]
                    self.initializer._red_anchor_positions[i + 1] = (cx, cy, cr)
                    print(f"    R{i+1}: ({cx:.0f}, {cy:.0f}) r={cr:.0f} 出现{cnt}帧")
            else:
                print(f"  [WARN] 只检测到 {red_count} 颗红球（期望 15 颗），可能部分红球被遮挡")

        # 更新当前的 _snooker_balls，使用锚点重新编号红球
        # 重新用最后一帧的检测结果 + 锚点匹配来生成最终锁定球列表
        final_reds = [b for b in self._snooker_balls if b.ball_type == "red" and b.is_active]
        red_number_map = self.initializer._match_red_to_anchors(
            [Ball(ball_id=-1, x=b.x, y=b.y, radius=b.radius,
                  color_name="红球", color_hex="#E03030", ball_type="red", confidence=1.0)
             for b in final_reds]
        )
        
        new_snooker_balls = []
        # 保留母球和彩球
        for b in self._snooker_balls:
            if b.ball_type != "red" or not b.is_active:
                new_snooker_balls.append(b)
        
        # 红球用锚点重新编号
        for i, rb in enumerate(final_reds):
            rn = red_number_map.get(id(rb), 0)
            if rn == 0:
                # 未匹配到锚点，用最近的红球编号
                rn = (i % 15) + 1
            new_snooker_balls.append(SnookerBall(
                id=rn, x=rb.x, y=rb.y, radius=rb.radius,
                color_name="红球", color_hex="#E03030",
                ball_type="red", red_number=rn,
                snooker_label=f"R{rn}", score_value=1,
                confidence=1.0, is_active=True,
                track_history=[(rb.x, rb.y)]
            ))
        
        self._snooker_balls = new_snooker_balls
        self._memory_locked = True
        
        total_active = sum(1 for b in self._snooker_balls if b.is_active)
        print(f"  [锁定记忆] 完成! 共锁定 {total_active} 颗活跃球（含 {red_count} 颗红球）")
        print(f"  [锁定记忆] 后续帧将使用匈牙利匹配+卡尔曼追踪\n")

    def _save_results(self, fps: float):
        """保存完整 JSON 结果（含规则引擎信息）"""
        result = {
            "video_path": self.video_path,
            "fps": fps,
            "game_type": "snooker",
            "tracking_mode": "hungarian_matching + kalman_filter",
            "total_processed_frames": len(self._frame_results),
            "balls_summary": [b.to_dict() for b in self._snooker_balls],
            "rule_engine_summary": self.rule_engine.get_summary(),
            "frame_results": self._frame_results,
        }

        json_path = self.output_dir / "snooker_track_result.json"
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)

        # 单独保存规则引擎事件日志
        events_path = self.output_dir / "snooker_rule_events.json"
        with open(events_path, "w", encoding="utf-8") as f:
            json.dump(self.rule_engine.events, f, ensure_ascii=False, indent=2)
        print(f"  [规则事件] 已保存到: {events_path}")

    def _save_summary(self):
        """保存摘要信息"""
        active = [b for b in self._snooker_balls if b.is_active]
        pocketed = [b for b in self._snooker_balls if not b.is_active]

        summary = {
            "game_type": "snooker",
            "initial_ball_count": len(self._snooker_balls),
            "active_balls": [
                {
                    "label": b.snooker_label,
                    "type": b.ball_type,
                    "position": (round(b.x, 1), round(b.y, 1)),
                    "score": b.score_value,
                }
                for b in active
            ],
            "pocketed_balls": [
                {
                    "label": b.snooker_label,
                    "type": b.ball_type,
                    "score": b.score_value,
                    "pocketed_at_frame": b.pocketed_frame,
                }
                for b in pocketed
            ],
        }

        # 添加规则引擎摘要
        summary["rule_engine"] = self.rule_engine.get_summary()
        summary["player_a_score"] = self.rule_engine.player_a_score
        summary["player_b_score"] = self.rule_engine.player_b_score
        summary["current_phase"] = self.rule_engine.phase.name

        json_path = self.output_dir / "snooker_track_summary.json"
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)

    def export_miniprogram_json(self, output_path: str = None):
        """
        导出微信小程序兼容的 JSON 格式
        坐标系映射到 800x400
        """
        if not self._frame_results:
            print("  [警告] 无帧结果可导出")
            return

        if output_path is None:
            output_path = str(self.output_dir / "snooker_miniprogram.json")

        # 获取第一帧的球位置来确定坐标映射
        first_frame = self._frame_results[0]
        all_x = [b["x"] for b in first_frame["balls"]]
        all_y = [b["y"] for b in first_frame["balls"]]

        if not all_x:
            return

        min_x, max_x = min(all_x), max(all_x)
        min_y, max_y = min(all_y), max(all_y)

        mp_frames = []
        for fr in self._frame_results:
            mp_balls = []
            for b in fr["balls"]:
                # 映射到 800x400
                mp_x = ((b["x"] - min_x) / max(max_x - min_x, 1)) * 700 + 50
                mp_y = ((b["y"] - min_y) / max(max_y - min_y, 1)) * 350 + 25
                mp_balls.append({
                    "label": b.get("snooker_label", ""),
                    "type": b.get("ball_type", ""),
                    "x": round(mp_x, 1),
                    "y": round(mp_y, 1),
                    "active": b.get("is_active", True),
                    "score": b.get("score_value", 0),
                    "redNumber": b.get("red_number", 0),
                })
            mp_frames.append({
                "frame": fr["frame"],
                "balls": mp_balls,
                "ruleInfo": {
                    "phase": fr.get("rule_info", {}).get("phase", "UNKNOWN"),
                    "playerA": fr.get("rule_info", {}).get("player_a_score", 0),
                    "playerB": fr.get("rule_info", {}).get("player_b_score", 0),
                    "currentPlayer": fr.get("rule_info", {}).get("current_player", "A"),
                    "redsOnTable": fr.get("rule_info", {}).get("reds_on_table", 0),
                }
            })

        mp_data = {
            "gameType": "snooker",
            "tableSize": {"width": 800, "height": 400},
            "totalFrames": len(mp_frames),
            "frames": mp_frames,
            "ruleEngineSummary": self.rule_engine.get_summary(),
            "players": [
                {"name": "选手A", "score": self.rule_engine.player_a_score},
                {"name": "选手B", "score": self.rule_engine.player_b_score},
            ],
        }

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(mp_data, f, ensure_ascii=False, indent=2)

        print(f"  [小程序数据] 已导出到: {output_path}")

    def stream_to_server(self, server_host: str = "127.0.0.1",
                         server_port: int = 8081,
                         process_every_n_frames: int = 3,
                         show_preview: bool = False,
                         max_fps: float = 30,
                         init_frame_offset: int = 0,
                         init_frames: int = 10,
                         tracking_mode: bool = True):
        """
        斯诺克追踪模式实时推送到微信小程序

        流程：
        1. 初始帧（静止画面）：多帧累积 + 投票锁定记忆（红球编号 R1~R15）
        2. 后续帧：匈牙利匹配 + 卡尔曼追踪 + 规则引擎
        3. 每帧标注结果通过 WebSocket 推送到 server.js
        """
        import socket
        import base64
        import time

        # 重置规则引擎
        self.rule_engine.reset()
        
        # ★ 重置记忆追踪状态
        self._memory_locked = False
        self._init_frame_idx = 0
        self._init_accumulated_reds = []
        self.initializer._red_anchor_positions.clear()

        mode_name = "记忆追踪" if tracking_mode else "实时识别"
        print(f"\n{'='*60}")
        print(f"  斯诺克追踪系统 → 微信小程序实时推送")
        print(f"  模式: {mode_name}")
        print(f"  目标服务器: ws://{server_host}:{server_port}")
        print(f"  处理间隔: 每 {process_every_n_frames} 帧")
        if tracking_mode:
            print(f"  初始化帧数: {init_frames}")
        print(f"{'='*60}\n")

        # 连接 WebSocket
        from billiard_system import BilliardRecognitionSystem
        ws_sock = BilliardRecognitionSystem._connect_websocket(server_host, server_port)
        if ws_sock is None:
            print("  [错误] 无法连接到服务器，请确保 server.js 已启动")
            return None
        print(f"  [连接] 已连接到 ws://{server_host}:{server_port}")

        cap = cv2.VideoCapture(self.video_path)
        if not cap.isOpened():
            raise RuntimeError(f"无法打开视频: {self.video_path}")

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        print(f"  视频: {Path(self.video_path).name}")
        print(f"  分辨率: {width}x{height} | FPS: {fps:.2f}")
        print(f"  总帧数: {total_frames}")
        print(f"  按 Ctrl+C 停止推送\n")

        # 帧率控制
        frame_interval = 1.0 / max_fps if max_fps > 0 else 0
        last_send_time = 0

        frame_idx = 0
        pushed_count = 0
        first_frame = True

        # 固定桌面/袋口
        locked_table: Optional[TableInfo] = None
        locked_pockets: Optional[List[Pocket]] = None

        try:
            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                # 跳到初始帧
                if first_frame and frame_idx < init_frame_offset:
                    frame_idx += 1
                    continue

                if not first_frame and frame_idx % process_every_n_frames != 0:
                    frame_idx += 1
                    continue

                timestamp = frame_idx / fps if fps > 0 else 0

                # --- 1. 桌面检测（首帧锁定） ---
                if locked_table is not None:
                    table_info = locked_table
                    pockets = locked_pockets
                else:
                    table_info = self.table_detector.detect(frame)
                    pockets = self.pocket_detector.detect(frame, table_info)
                    if len(table_info.table_corners) >= 4:
                        locked_table = table_info
                        locked_pockets = pockets
                        print(f"  [锁定] 桌面: {table_info.table_width:.0f}x{table_info.table_height:.0f}px")

                # --- 2. 球检测/追踪 ---
                if tracking_mode:
                    if not self._memory_locked:
                        # ★ 初始化阶段：多帧累积 + 投票锁定
                        self._snooker_balls = self.initializer.realtime_detect(
                            frame, table_info, pockets
                        )
                        self._accumulate_init_frame(self._snooker_balls)
                        self._init_frame_idx += 1
                        
                        if self._init_frame_idx >= init_frames:
                            self._lock_memory()
                            # 用锁定的球初始化追踪器
                            self.tracker.reset(self._snooker_balls, frame)
                    else:
                        # ★ 追踪阶段：匈牙利匹配 + 卡尔曼滤波
                        self._snooker_balls = self.tracker.track(
                            frame, table_info, pockets, frame_idx
                        )
                else:
                    # 非追踪模式：每帧完全重新识别
                    self._snooker_balls = self.initializer.realtime_detect(
                        frame, table_info, pockets
                    )
                first_frame = False

                # --- 规则引擎判定 ---
                rule_info = self.rule_engine.process_frame(
                    self._snooker_balls, frame_idx, pockets
                )

                # --- 帧率控制 ---
                current_time = time.time()
                elapsed = current_time - last_send_time
                if elapsed < frame_interval:
                    time.sleep(frame_interval - elapsed)
                last_send_time = time.time()

                # --- 生成标注可视化（含规则引擎信息） ---
                vis_frame = self.visualizer.draw_snooker_with_rules(
                    frame, self._snooker_balls, pockets, table_info, frame_idx, rule_info
                )

                # 缩小后编码
                preview_h = 1080
                preview_w = int(vis_frame.shape[1] * preview_h / vis_frame.shape[0])
                vis_preview = cv2.resize(vis_frame, (preview_w, preview_h))
                _, vis_buffer = cv2.imencode('.jpg', vis_preview, [cv2.IMWRITE_JPEG_QUALITY, 90])
                vis_base64 = base64.b64encode(vis_buffer).decode('utf-8')

                # --- 构建推送数据 ---
                active_balls = [b for b in self._snooker_balls if b.is_active]
                pocketed_balls = [b for b in self._snooker_balls if not b.is_active]

                frame_data = {
                    "type": "frame",
                    "frameNumber": frame_idx,
                    "timestamp": round(timestamp, 2),
                    "gameType": "snooker",
                    "originalImage": vis_base64,
                    "processedImage": vis_base64,
                    "videoWidth": vis_preview.shape[1],
                    "videoHeight": vis_preview.shape[0],
                    "balls": [{
                        "id": b.id,
                        "x": round(b.x, 1),
                        "y": round(b.y, 1),
                        "radius": round(b.radius, 1),
                        "color": b.color_hex,
                        "colorName": b.snooker_label,  # 显示 R1~R15, 母球, 黄(2分) 等
                        "ballType": b.ball_type,
                        "confidence": b.confidence,
                        "snookerLabel": b.snooker_label,
                        "scoreValue": b.score_value,
                        "redNumber": b.red_number,
                        "pocketed": not b.is_active
                    } for b in self._snooker_balls],
                    "pockets": [{
                        "id": p.pocket_id,
                        "x": round(p.x, 1),
                        "y": round(p.y, 1),
                        "radius": round(p.radius, 1),
                        "position": p.position
                    } for p in pockets],
                    "tableInfo": {
                        "corners": table_info.table_corners,
                        "center": list(table_info.table_center),
                        "width": round(table_info.table_width, 1),
                        "height": round(table_info.table_height, 1)
                    },
                    "ruleInfo": {
                        "phase": rule_info.get("phase", "UNKNOWN"),
                        "playerA": rule_info.get("player_a_score", 0),
                        "playerB": rule_info.get("player_b_score", 0),
                        "currentPlayer": rule_info.get("current_player", "A"),
                        "breakScore": rule_info.get("break_score", 0),
                        "redsOnTable": rule_info.get("reds_on_table", 0),
                        "foulCount": rule_info.get("foul_count", 0),
                    },
                    "engineState": "running",
                    "serverTimestamp": int(time.time() * 1000)
                }

                # --- 发送 ---
                try:
                    json_str = json.dumps(frame_data, ensure_ascii=False,
                                          default=_numpy_json_default)
                    BilliardRecognitionSystem._send_ws_frame(ws_sock, json_str)
                    pushed_count += 1
                except Exception as e:
                    print(f"  [发送失败] 帧 #{frame_idx}: {e}")
                    break

                # --- 预览 ---
                if show_preview:
                    cv2.imshow("Snooker Tracker (Live)", cv2.resize(vis_frame, (960, 540)))
                    if cv2.waitKey(1) & 0xFF == ord('q'):
                        break

                if pushed_count % 30 == 0:
                    active = sum(1 for b in self._snooker_balls if b.is_active)
                    pocked = sum(1 for b in self._snooker_balls if not b.is_active)
                    print(f"  帧 #{frame_idx}: 活跃={active} 进袋={pocked} "
                          f"({100*frame_idx/max(total_frames,1):.1f}%) | "
                          f"已推送 {pushed_count} 帧")

                frame_idx += 1

        except KeyboardInterrupt:
            print("\n  [中断] 用户停止推送")
        finally:
            cap.release()
            if show_preview:
                cv2.destroyAllWindows()
            if ws_sock:
                try:
                    ws_sock.close()
                except:
                    pass

        print(f"\n  推送完成! 共推送 {pushed_count} 帧到小程序")
        print(f"{'='*60}\n")
        return pushed_count


# ============================================================
# 命令行入口
# ============================================================

def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="斯诺克追踪系统 —— 初始帧识别 + 持续追踪",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  # 基本使用
  python snooker_tracker.py 斯诺克.mp4 -o output

  # 实时预览 + 密集追踪
  python snooker_tracker.py 斯诺克.mp4 -o output -n 2 -p

  # 指定初始帧（跳过片头）
  python snooker_tracker.py 斯诺克.mp4 -o output --init-frame 30

  # 导出小程序 JSON
  python snooker_tracker.py 斯诺克.mp4 -o output --miniprogram
        """
    )
    parser.add_argument("video", help="输入视频文件路径")
    parser.add_argument("-o", "--output", default="output",
                       help="输出目录 (默认: output)")
    parser.add_argument("-n", "--every", type=int, default=3,
                       help="每N帧处理一次 (默认: 3，追踪模式可以更密集)")
    parser.add_argument("-p", "--preview", action="store_true",
                       help="实时显示预览窗口")
    parser.add_argument("--init-frame", type=int, default=0,
                       help="初始帧偏移（跳过多余开头帧，默认: 0）")
    parser.add_argument("--miniprogram", nargs="?", const="",
                       help="导出小程序兼容 JSON 文件 (可选指定路径)")

    args = parser.parse_args()

    if not os.path.exists(args.video):
        print(f"错误: 视频文件不存在: {args.video}")
        sys.exit(1)

    system = SnookerTrackingSystem(args.video, output_dir=args.output)

    balls = system.process(
        process_every_n_frames=args.every,
        init_frame_offset=args.init_frame,
        show_preview=args.preview
    )

    # 导出小程序 JSON
    if args.miniprogram is not None:
        mp_path = args.miniprogram if args.miniprogram else None
        system.export_miniprogram_json(output_path=mp_path)


if __name__ == "__main__":
    main()
