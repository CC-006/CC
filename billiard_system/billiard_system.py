"""
台球桌面实时识别 + 击球路径可视化系统
支持：中式八球 / 斯诺克 两种玩法自动识别
输入：本地视频文件 / 摄像头
输出：JSON 数据文件 + 可视化视频 + 实时 WebSocket 推送到微信小程序
"""

import cv2
import numpy as np
import json
import base64
import os
import sys
import socket
import struct
import threading
import time
from collections import defaultdict
from pathlib import Path
from dataclasses import dataclass, field, asdict
from PIL import Image, ImageDraw, ImageFont
from typing import List, Tuple, Optional, Dict, Any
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




# ============================================================
# 数据模型
# ============================================================

class GameType(Enum):
    CHINESE_EIGHT = "chinese_eight"   # 中式八球 (15颗目标球 + 1颗母球)
    SNOOKER = "snooker"               # 斯诺克 (15红 + 6彩 + 1母球)
    UNKNOWN = "unknown"

@dataclass
class Ball:
    """单颗球的数据"""
    ball_id: int
    x: float          # 中心 x 像素坐标
    y: float          # 中心 y 像素坐标
    radius: float     # 半径（像素）
    color_name: str   # 颜色名称
    color_hex: str    # 十六进制颜色
    ball_type: str    # "cue" 母球 / "solid" 全色 / "stripe" 花色 / "red" 红球 / "color" 彩球 / "black" 黑八
    confidence: float = 1.0  # 检测置信度

@dataclass
class Pocket:
    """袋口数据"""
    pocket_id: int
    x: float
    y: float
    radius: float
    position: str  # "top_left", "top_center", "top_right", "bottom_left", "bottom_center", "bottom_right"

@dataclass
class TableInfo:
    """球桌信息"""
    game_type: str = "unknown"           # 玩法类型
    table_corners: List[Tuple[int, int]] = field(default_factory=list)  # 桌面四角
    table_center: Tuple[float, float] = (0, 0)
    table_width: float = 0.0
    table_height: float = 0.0
    green_mask_area: float = 0.0  # 绿色桌面区域占比

@dataclass
class FrameResult:
    """单帧识别结果"""
    frame_index: int
    timestamp_sec: float
    game_type: str = "unknown"
    table_info: Dict[str, Any] = field(default_factory=dict)
    balls: List[Dict[str, Any]] = field(default_factory=list)
    pockets: List[Dict[str, Any]] = field(default_factory=list)
    shot_suggestion: Optional[Dict[str, Any]] = None  # 击球建议

@dataclass
class SessionResult:
    """整个视频的识别结果"""
    video_path: str
    total_frames: int
    fps: float
    duration_sec: float
    game_type: str = "unknown"
    frames: List[FrameResult] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "video_path": self.video_path,
            "total_frames": self.total_frames,
            "fps": self.fps,
            "duration_sec": self.duration_sec,
            "game_type": self.game_type,
            "frames": [asdict(f) for f in self.frames]
        }


# ============================================================
# 颜色定义
# ============================================================

# 斯诺克球颜色
SNOOKER_COLORS = {
    "white":  {"name": "白球(母球)", "hex": "#FFFFFF", "type": "cue",    "hsv_range": ([0, 0, 210], [180, 25, 255])},
    "red":    {"name": "红球",       "hex": "#E03030", "type": "red",    "hsv_range": ([0, 100, 80], [10, 255, 255])},
    "yellow": {"name": "黄球(2分)",  "hex": "#E0E030", "type": "color",  "hsv_range": ([25, 100, 100], [35, 255, 255])},
    "green":  {"name": "绿球(3分)",  "hex": "#30A030", "type": "color",  "hsv_range": ([40, 100, 60], [80, 255, 255])},
    "brown":  {"name": "棕球(4分)",  "hex": "#8B4513", "type": "color",  "hsv_range": ([10, 100, 40], [22, 255, 200])},
    "blue":   {"name": "蓝球(5分)",  "hex": "#3030E0", "type": "color",  "hsv_range": ([100, 100, 60], [130, 255, 255])},
    "pink":   {"name": "粉球(6分)",  "hex": "#E080B0", "type": "color",  "hsv_range": ([140, 60, 100], [170, 255, 255])},
    "black":  {"name": "黑球(7分)",  "hex": "#202020", "type": "color",  "hsv_range": ([0, 0, 0], [180, 60, 60])},
}

# 中式八球颜色
CHINESE_EIGHT_COLORS = {
    "white":  {"name": "白球(母球)", "hex": "#FFFFFF", "type": "cue",     "hsv_range": ([0, 0, 210], [180, 25, 255])},
    "yellow": {"name": "1号/9号(黄)", "hex": "#E0D030", "type": "solid",  "hsv_range": ([25, 100, 120], [35, 255, 255])},
    "blue":   {"name": "2号/10号(蓝)", "hex": "#3030C0", "type": "solid",  "hsv_range": ([100, 100, 60], [130, 255, 255])},
    "red":    {"name": "3号/11号(红)", "hex": "#D03030", "type": "solid",  "hsv_range": ([0, 120, 80], [10, 255, 255])},
    "purple": {"name": "4号/12号(紫)", "hex": "#8030A0", "type": "solid",  "hsv_range": ([135, 100, 60], [160, 255, 255])},
    "orange": {"name": "5号/13号(橙)", "hex": "#E08030", "type": "solid",  "hsv_range": ([8, 120, 120], [20, 255, 255])},
    "green":  {"name": "6号/14号(绿)", "hex": "#308030", "type": "solid",  "hsv_range": ([40, 100, 60], [80, 255, 255])},
    "maroon": {"name": "7号/15号(棕)", "hex": "#803030", "type": "solid",  "hsv_range": ([0, 100, 40], [10, 255, 180])},
    "black":  {"name": "8号(黑八)",   "hex": "#101010", "type": "black",   "hsv_range": ([0, 0, 0], [180, 50, 50])},
}


# ============================================================
# 桌面检测器 —— 基于 HSV 绿色区域提取桌面
# ============================================================

class TableDetector:
    """检测台球桌面区域（绿色台呢）"""

    # 台球桌绿色 HSV 范围（更精准的绿色台呢）
    GREEN_LOWER = np.array([40, 55, 50])
    GREEN_UPPER = np.array([78, 255, 245])

    def detect(self, frame: np.ndarray) -> TableInfo:
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, self.GREEN_LOWER, self.GREEN_UPPER)

        # 形态学操作：去噪 + 填充孔洞
        kernel_small = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        kernel_tiny = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel_small, iterations=1)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel_tiny, iterations=1)

        # 腐蚀操作：向内收缩掩码，去掉边界附近的棕色边框
        kernel_erode = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
        mask = cv2.erode(mask, kernel_erode, iterations=1)

        # 找最大轮廓作为桌面
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return TableInfo()

        largest = max(contours, key=cv2.contourArea)

        # 将轮廓进一步向内缩 3%，确保不包含边框
        M = cv2.moments(largest)
        if M["m00"] > 0:
            cx, cy = M["m10"] / M["m00"], M["m01"] / M["m00"]
        else:
            cx, cy = np.mean(largest.reshape(-1, 2), axis=0)
        largest_shrunk = np.array([
            [int((p[0][0] - cx) * 0.97 + cx), int((p[0][1] - cy) * 0.97 + cy)]
            for p in largest
        ], dtype=np.int32)

        # 多边形近似获取四角
        epsilon = 0.015 * cv2.arcLength(largest_shrunk, True)
        approx = cv2.approxPolyDP(largest_shrunk, epsilon, True)

        table_corners = []
        if len(approx) == 4:
            pts = approx.reshape(4, 2)
            table_corners = self._order_corners_consistent(pts)
        else:
            rect = cv2.minAreaRect(largest_shrunk)
            box = cv2.boxPoints(rect)
            table_corners = self._order_corners_consistent(box)

        # 转换为整数元组列表
        table_corners = [(int(p[0]), int(p[1])) for p in table_corners]

        # --- 强制矫正：让上下边水平 ---
        # 对于俯拍视角，top_left 和 top_right 的 y 应该相同，
        # bottom_left 和 bottom_right 的 y 也应该相同
        tl, tr, br, bl = table_corners
        avg_top_y = (tl[1] + tr[1]) // 2
        avg_bottom_y = (bl[1] + br[1]) // 2
        table_corners = [
            (tl[0], avg_top_y),      # top_left
            (tr[0], avg_top_y),      # top_right
            (br[0], avg_bottom_y),   # bottom_right
            (bl[0], avg_bottom_y),   # bottom_left
        ]

        # 计算桌面参数：width=长边(左右方向), height=短边(上下方向)
        cx = sum(p[0] for p in table_corners) / 4
        cy = sum(p[1] for p in table_corners) / 4

        if len(table_corners) >= 4:
            # 上边(top_left -> top_right) 和 下边(bottom_left -> bottom_right) 是长边
            top_edge_len = np.linalg.norm(np.array(table_corners[0]) - np.array(table_corners[1]))
            bottom_edge_len = np.linalg.norm(np.array(table_corners[3]) - np.array(table_corners[2]))
            # 左边(top_left -> bottom_left) 和 右边(top_right -> bottom_right) 是短边
            left_edge_len = np.linalg.norm(np.array(table_corners[0]) - np.array(table_corners[3]))
            right_edge_len = np.linalg.norm(np.array(table_corners[1]) - np.array(table_corners[2]))

            tw = (top_edge_len + bottom_edge_len) / 2  # 长边（桌面宽度）
            th = (left_edge_len + right_edge_len) / 2  # 短边（桌面高度）
        else:
            tw, th = 0, 0

        mask_area = cv2.countNonZero(mask) / (frame.shape[0] * frame.shape[1])

        return TableInfo(
            game_type="unknown",
            table_corners=table_corners,
            table_center=(float(cx), float(cy)),
            table_width=float(tw),
            table_height=float(th),
            green_mask_area=float(mask_area)
        )

    def _order_corners_consistent(self, pts: np.ndarray) -> list:
        """
        将4个角点排序为统一顺序：[top_left, top_right, bottom_right, bottom_left]
        基于凸包和边方向，确保 top/bottom 边水平、left/right 边垂直。
        """
        pts = np.array(pts).reshape(4, 2)

        # 计算凸包（确保按轮廓顺序排列）
        hull = cv2.convexHull(pts.astype(np.float32))
        hull_pts = hull.reshape(-1, 2)

        if len(hull_pts) != 4:
            # 回退：按重心极角排序
            center = np.mean(pts, axis=0)
            angles = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
            sorted_idx = np.argsort(angles)
            hull_pts = pts[sorted_idx]

        # 按 y 坐标排序找出上排和下排
        sorted_by_y = sorted(range(4), key=lambda i: hull_pts[i][1])
        top_indices = sorted_by_y[:2]    # y 较小的两个点
        bottom_indices = sorted_by_y[2:]  # y 较大的两个点

        # 上排按 x 排序：x 小的为 top_left，x 大的为 top_right
        top_sorted = sorted(top_indices, key=lambda i: hull_pts[i][0])
        tl = hull_pts[top_sorted[0]]
        tr = hull_pts[top_sorted[1]]

        # 下排按 x 排序：x 小的为 bottom_left，x 大的为 bottom_right
        bottom_sorted = sorted(bottom_indices, key=lambda i: hull_pts[i][0])
        bl = hull_pts[bottom_sorted[0]]
        br = hull_pts[bottom_sorted[1]]

        return [tuple(tl), tuple(tr), tuple(br), tuple(bl)]

    def _order_corners_perspective(self, pts: np.ndarray) -> list:
        """
        将4个角点排序为 [top_left, top_right, bottom_right, bottom_left]。
        不做任何水平矫正，完全保留原始透视变形。
        """
        pts = np.array(pts).reshape(4, 2).astype(np.float32)

        # 计算重心
        center = np.mean(pts, axis=0)

        # 按极角排序（绕重心逆时针），保证4点按轮廓顺序排列
        angles = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
        sorted_idx = np.argsort(angles)
        ordered = pts[sorted_idx]

        # 按 y 坐标分上排和下排
        sorted_by_y = np.argsort(ordered[:, 1])
        top_idx = sorted_by_y[:2]      # y 较小的2个（上排）
        bottom_idx = sorted_by_y[2:]   # y 较大的2个（下排）

        # 上排按 x 分左右
        top_sorted = ordered[top_idx]
        tl = top_sorted[np.argmin(top_sorted[:, 0])]
        tr = top_sorted[np.argmax(top_sorted[:, 0])]

        # 下排按 x 分左右
        bottom_sorted = ordered[bottom_idx]
        bl = bottom_sorted[np.argmin(bottom_sorted[:, 0])]
        br = bottom_sorted[np.argmax(bottom_sorted[:, 0])]

        return [(int(tl[0]), int(tl[1])),
                (int(tr[0]), int(tr[1])),
                (int(br[0]), int(br[1])),
                (int(bl[0]), int(bl[1]))]


# ============================================================
# 袋口检测器 —— 基于桌面角点和边缘检测
# ============================================================

class PocketDetector:
    """
    检测 6 个袋口位置。
    标准台球桌的6个袋口分布：
      - 四个角：左上、右上、左下、右下
      - 长边中点：两个中袋在长边中点
    自动判断拍摄视角（俯拍=上下是长边，侧面=左右是长边）
    """

    def detect(self, frame: np.ndarray, table_info: TableInfo) -> List[Pocket]:
        if len(table_info.table_corners) < 4:
            h, w = frame.shape[:2]
            return self._fallback_detect(w, h)

        corners = table_info.table_corners
        tl = np.array(corners[0])
        tr = np.array(corners[1])
        br = np.array(corners[2])
        bl = np.array(corners[3])

        # 计算四条边的长度
        top_edge_len = np.linalg.norm(tr - tl)      # 上边
        bottom_edge_len = np.linalg.norm(br - bl)    # 下边
        left_edge_len = np.linalg.norm(bl - tl)      # 左边
        right_edge_len = np.linalg.norm(br - tr)     # 右边

        avg_horiz = (top_edge_len + bottom_edge_len) / 2  # 水平方向（上下边）
        avg_vert = (left_edge_len + right_edge_len) / 2   # 垂直方向（左右边）

        pocket_radius = int(min(table_info.table_width, table_info.table_height) * 0.035)

        if avg_horiz > avg_vert:
            # 俯拍视角：上下边是长边，中袋在上下边中点
            top_center = ((tl + tr) / 2).astype(float)
            bottom_center = ((bl + br) / 2).astype(float)

            pockets = [
                Pocket(1, float(tl[0]), float(tl[1]), pocket_radius, "top_left"),
                Pocket(2, float(tr[0]), float(tr[1]), pocket_radius, "top_right"),
                Pocket(3, float(top_center[0]), float(top_center[1]), pocket_radius, "top_center"),
                Pocket(4, float(br[0]), float(br[1]), pocket_radius, "bottom_right"),
                Pocket(5, float(bl[0]), float(bl[1]), pocket_radius, "bottom_left"),
                Pocket(6, float(bottom_center[0]), float(bottom_center[1]), pocket_radius, "bottom_center"),
            ]
        else:
            # 侧面视角：左右边是长边，中袋在左右边中点
            left_raw_x = (tl[0] + bl[0]) / 2
            right_raw_x = (tr[0] + br[0]) / 2
            center_x = (tl[0] + tr[0] + bl[0] + br[0]) / 4

            left_center_x = int(left_raw_x * 0.925 + center_x * 0.075)
            left_center_y = int(tl[1] * 0.60 + bl[1] * 0.38)
            right_center_x = int(right_raw_x * 0.925 + center_x * 0.075)
            right_center_y = int(tr[1] * 0.60 + br[1] * 0.38)

            pockets = [
                Pocket(1, float(tl[0]), float(tl[1]), pocket_radius, "top_left"),
                Pocket(2, float(tr[0]), float(tr[1]), pocket_radius, "top_right"),
                Pocket(3, float(right_center_x), float(right_center_y), pocket_radius, "right_center"),
                Pocket(4, float(br[0]), float(br[1]), pocket_radius, "bottom_right"),
                Pocket(5, float(bl[0]), float(bl[1]), pocket_radius, "bottom_left"),
                Pocket(6, float(left_center_x), float(left_center_y), pocket_radius, "left_center"),
            ]

        return pockets

    def _fallback_detect(self, w: int, h: int) -> List[Pocket]:
        """回退方案：根据画面宽高比判断视角"""
        r = int(min(w, h) * 0.03)
        margin_x = int(w * 0.06)
        margin_y = int(h * 0.06)

        if w > h:
            # 宽画面：左右是长边，中袋在左右中点
            return [
                Pocket(1, margin_x, margin_y, r, "top_left"),
                Pocket(2, w - margin_x, margin_y, r, "top_right"),
                Pocket(3, w - margin_x, h / 2, r, "right_center"),
                Pocket(4, w - margin_x, h - margin_y, r, "bottom_right"),
                Pocket(5, margin_x, h - margin_y, r, "bottom_left"),
                Pocket(6, margin_x, h / 2, r, "left_center"),
            ]
        else:
            # 高画面或正方形：上下是长边，中袋在上下中点
            return [
                Pocket(1, margin_x, margin_y, r, "top_left"),
                Pocket(2, w - margin_x, margin_y, r, "top_right"),
                Pocket(3, w / 2, margin_y, r, "top_center"),
                Pocket(4, w - margin_x, h - margin_y, r, "bottom_right"),
                Pocket(5, margin_x, h - margin_y, r, "bottom_left"),
                Pocket(6, w / 2, h - margin_y, r, "bottom_center"),
            ]


# ============================================================
# 球体检测器 —— 颜色分割 + 轮廓检测
# ============================================================

class BallDetector:
    """基于 HSV 颜色分割 + HoughCircles 辅助检测台球"""

    # 各颜色球的 HSV 范围（下限, 上限, 颜色名, Hex, 类型）
    # 注意：这些是基础值，运行时会根据光照条件动态调整
    # 这是中式八球（非斯诺克）默认范围，采用严格阈值减少误检
    COLOR_RANGES = [
        # 白球：高亮度 + 低饱和度（严格限制，避免半色球白色面朝上误判）
        # ★ 收紧：S上限从35→30，V下限从210→220，减少花球白色面误检
        (np.array([0, 0, 220]), np.array([180, 30, 255]), "白球(母球)", "#FFFFFF", "cue"),
        # 黑球：低亮度 + 任意饱和度（覆盖纯黑到深灰）
        (np.array([0, 0, 0]), np.array([180, 255, 50]), "黑球", "#101010", "black"),
        # 红色（H: 0-12 和 168-180，降低饱和度阈值以捕捉暗光红球）
        (np.array([0, 55, 50]), np.array([12, 255, 255]), "红球", "#D03030", "red"),
        (np.array([168, 55, 50]), np.array([180, 255, 255]), "红球", "#D03030", "red"),
        # 粉色（H: 145-180，扩大范围覆盖反光/暗光半粉球，降低 S/V 下限）
        (np.array([145, 30, 45]), np.array([180, 255, 255]), "粉球", "#E080B0", "solid"),
        # 黄色（H: 18-38，覆盖金黄到浅黄）
        (np.array([18, 70, 60]), np.array([38, 255, 255]), "黄球", "#E0D030", "solid"),
        # 绿色（H: 35-92，覆盖深绿到亮绿，降低 S 下限以覆盖半绿球/暗光绿球）
        # ★ 扩展：H下限从40→35（覆盖黄绿边界），H上限从88→92（覆盖蓝绿边界）
        # ★ 降低S下限：40→30（花球绿色面面积减半，饱和度被稀释）
        (np.array([35, 30, 35]), np.array([92, 255, 255]), "绿球", "#308030", "solid"),
        # 蓝色（H: 88-132，覆盖深蓝到浅蓝）
        (np.array([88, 55, 45]), np.array([132, 255, 255]), "蓝球", "#3030C0", "solid"),
        # 紫色（H: 132-152，避免和粉色重叠）
        (np.array([132, 55, 50]), np.array([152, 255, 255]), "紫球", "#8030A0", "solid"),
        # 橙色/棕色（H: 8-26，覆盖橙到棕，降低S下限以覆盖半橙球）
        # ★ 扩展：H下限从10→8，H上限从22→26
        # ★ 降低S下限：65→50（花球橙色面面积减半，饱和度被稀释）
        # ★ 降低V下限：55→45（暗光下橙色V可能偏低）
        (np.array([8, 50, 45]), np.array([26, 255, 255]), "橙球", "#E08030", "solid"),
        # 棕球（H: 3-18，覆盖深棕到红棕，S中低V中等，独立范围确保不依赖橙球）
        (np.array([3, 30, 35]), np.array([18, 200, 180]), "棕球", "#8B4513", "solid"),
    ]

    # 肤色 HSV 范围（用于排除球员手部/身体误检）
    # 肤色特征：H: 0-28, S: 30-210, V: 45-235
    SKIN_LOWER = np.array([0, 30, 45])
    SKIN_UPPER = np.array([28, 210, 235])

    # 斯诺克专用颜色范围（更精确，避免与中式八球半色球逻辑混淆）
    SNOOKER_COLOR_RANGES = [
        # 白球/母球：高亮度低饱和度（降低V下限覆盖暗光场景）
        (np.array([0, 0, 100]), np.array([180, 80, 255]), "白球(母球)", "#FFFFFF", "cue"),
        # 黑球：低亮度（V上限105覆盖反光场景）
        (np.array([0, 0, 0]), np.array([180, 255, 105]), "黑球", "#101010", "color"),
        # 红球（15颗）：★ 极暗场景下红球 V 可能低至 18-25，S 下限也需放宽
        # 暗光下红球在绿色桌布上，S 可能降到 35 左右但仍与桌布有区分
        # H:0-28 覆盖红到橙红（实际采样中部分红球 H 偏到 20+）
        (np.array([0, 35, 18]), np.array([28, 255, 255]), "红球", "#D03030", "red"),
        # 红球 H:170-180 范围（避开粉球 H:148-170），同样放宽V下限
        (np.array([170, 35, 18]), np.array([180, 255, 255]), "红球", "#D03030", "red"),
        # 红球补充：H:158-169 中等饱和高亮
        (np.array([158, 90, 40]), np.array([169, 255, 255]), "红球", "#D03030", "red"),
        # 黄球(2分)：H 18-42
        (np.array([18, 60, 50]), np.array([42, 255, 255]), "黄球", "#E0D030", "color"),
        # 绿球(3分)：H 38-88
        (np.array([38, 50, 30]), np.array([88, 255, 230]), "绿球", "#308030", "color"),
        # 棕球(4分)：H 3-30
        (np.array([3, 30, 25]), np.array([30, 255, 195]), "棕球", "#8B4513", "color"),
        # 蓝球(5分)：H 88-142
        (np.array([88, 40, 25]), np.array([142, 255, 235]), "蓝球", "#3030C0", "color"),
        # 粉球(6分)：H 145-175
        (np.array([145, 55, 50]), np.array([175, 255, 255]), "粉球", "#E080B0", "color"),
    ]

    def __init__(self, game_type: str = "auto", use_yolo: bool = False,
                 init_frames: int = 10, tracking_mode: bool = False):
        self.game_type = game_type
        self.min_radius = 8
        self.max_radius = 45
        self.min_area = 100
        # 母球锁定：上一帧确认的母球位置（用于跨帧追踪）
        self._locked_cue_position: Optional[Tuple[float, float]] = None
        self._locked_cue_radius: Optional[float] = None
        self._cue_lock_frames: int = 0  # 母球锁定的连续帧数

        # --- 时序跟踪器：存储每颗球的运动轨迹 ---
        self._track_history: Dict[int, List[Tuple[float, float]]] = {}  # ball_id -> [(x,y), ...]
        self._track_colors: Dict[int, Tuple[str, str, str, float]] = {}  # ball_id -> (name, hex, type, conf)
        self._track_lost_count: Dict[int, int] = {}  # ball_id -> 连续丢失帧数
        self._track_max_age: int = 10  # 最大允许丢失的帧数
        self._next_track_id: int = 0

        # === 记忆初始化 + 纯追踪模式 ===
        # 核心思路：初始几帧做完整颜色识别并记住，后续帧只做纯位置追踪
        self._tracking_mode = tracking_mode  # 是否启用记忆追踪模式
        self._init_frames_count = init_frames  # 初始化需要的帧数
        self._memory_phase = "init"  # "init" 初始化阶段 | "tracking" 追踪阶段
        self._init_frame_idx = 0  # 当前初始化帧计数
        # 记忆数据库：{track_id: {color_name, color_hex, ball_type, confidence, positions: [(x,y),...]}}
        self._ball_memory: Dict[int, Dict[str, Any]] = {}
        # 初始化阶段多帧投票：{track_id: {color_name: count, ...}}
        self._init_votes: Dict[int, Dict[str, int]] = {}
        self._memory_locked = False  # 记忆是否已锁定
        # 追踪阶段纯位置检测去重
        self._tracking_positions: set = set()

        # --- YOLO 集成（可选增强） ---
        self._yolo_model = None
        self._use_yolo = use_yolo
        if use_yolo:
            try:
                from ultralytics import YOLO
                self._yolo_model = YOLO("yolov8n.pt")  # 通用预训练模型，也可以加载台球专用模型
                print("  [YOLO] 已加载 YOLOv8 模型作为辅助检测器")
            except ImportError:
                print("  [YOLO] ultralytics 未安装，回退到纯传统 CV 模式")
                self._use_yolo = False
            except Exception as e:
                print(f"  [YOLO] 加载失败: {e}，回退到纯传统 CV 模式")
                self._use_yolo = False

        # --- 光照自适应参数 ---
        self._brightness_offset: float = 0.0  # V 通道偏移量
        self._saturation_scale: float = 1.0   # S 通道缩放因子

    # ★ 性能优化：CLAHE 对象在 __init__ 中预创建，避免每帧重建
    _clahe_obj = None

    @staticmethod
    def _preprocess_frame(frame: np.ndarray) -> np.ndarray:
        """
        光照自适应预处理：
        1. 轻量 CLAHE 自适应直方图均衡化（提升暗光区域对比度）
        2. 轻度高斯去噪（减少台呢纹理干扰）
        返回增强后的 BGR 帧
        ★ 性能优化：CLAHE 对象复用，避免每帧重建
        """
        # 转到 LAB 色彩空间（L 通道独立于颜色）
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        l_channel, a_channel, b_channel = cv2.split(lab)

        # CLAHE：复用预创建对象
        if BallDetector._clahe_obj is None:
            BallDetector._clahe_obj = cv2.createCLAHE(clipLimit=1.2, tileGridSize=(20, 20))
        l_channel = BallDetector._clahe_obj.apply(l_channel)

        # 合并并转回 BGR
        lab = cv2.merge([l_channel, a_channel, b_channel])
        enhanced = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)

        # 轻度高斯模糊去噪
        enhanced = cv2.GaussianBlur(enhanced, (3, 3), 0.8)

        return enhanced

    def _adjust_thresholds_for_lighting(self, hsv: np.ndarray, table_mask: np.ndarray):
        """
        根据桌面区域的实际亮度，动态调整 HSV 检测阈值。
        桌面区域 V 中位数偏暗 → 降低 V 下限；偏亮 → 不做调整。
        """
        if table_mask is None or cv2.countNonZero(table_mask) < 100:
            self._brightness_offset = 0.0
            self._saturation_scale = 1.0
            return

        # 只取桌面区域的像素
        table_pixels = hsv[table_mask > 0]
        if len(table_pixels) < 100:
            self._brightness_offset = 0.0
            self._saturation_scale = 1.0
            return

        median_v = np.median(table_pixels[:, 2])
        median_s = np.median(table_pixels[:, 1])

        # 参考亮度 140（标准台球厅光照下的桌面 V 值）
        ref_v = 140.0
        ref_s = 70.0

        # V 偏移：桌面越暗，阈值越往下调
        self._brightness_offset = max(-50.0, min(0.0, median_v - ref_v))

        # S 缩放：桌面饱和度越低，阈值越往下调
        if median_s > 10:
            self._saturation_scale = min(1.3, max(0.7, ref_s / median_s))
        else:
            self._saturation_scale = 1.0

    def _get_adjusted_range(self, lower: np.ndarray, upper: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """根据光照偏移量调整 HSV 范围"""
        adj_lower = lower.copy().astype(np.float32)
        adj_upper = upper.copy().astype(np.float32)

        # V 通道调整
        adj_lower[2] = max(0, adj_lower[2] + self._brightness_offset)
        adj_upper[2] = min(255, max(adj_lower[2] + 10, adj_upper[2] + self._brightness_offset * 0.5))

        # S 通道调整
        adj_lower[1] = max(0, adj_lower[1] * self._saturation_scale)
        adj_upper[1] = min(255, adj_upper[1] * (1.0 / self._saturation_scale))

        return adj_lower.astype(np.uint8), adj_upper.astype(np.uint8)

    def _hough_circle_detect(self, gray: np.ndarray, table_mask: np.ndarray,
                              min_r: int, max_r: int) -> List[Tuple[int, int, int]]:
        """
        HoughCircles 梯度法检测圆形，作为 HSV 分割的补充。
        对白球和深色球特别有效。
        
        ★ 初始化阶段使用更宽松的参数（param2 更低）以检测更多球，
        追踪阶段使用严格参数减少假阳性。
        """
        # 在桌面掩码内检测
        masked_gray = cv2.bitwise_and(gray, gray, mask=table_mask)

        # 更强的模糊减少噪声（防止纹理被误检为圆）
        blurred = cv2.GaussianBlur(masked_gray, (7, 7), 1.5)

        # 初始化阶段用更宽松的参数
        if self._tracking_mode and self._memory_phase == "init":
            param2 = 12  # 更低 = 更多圆
        else:
            param2 = 22  # 更严格 = 更少假阳性

        circles = cv2.HoughCircles(
            blurred, cv2.HOUGH_GRADIENT,
            dp=1.2, minDist=min_r * 2,       # 减小最小间距（斯诺克球密集）
            param1=40, param2=param2,
            minRadius=min_r, maxRadius=max_r
        )

        result = []
        if circles is not None:
            circles = np.uint16(np.around(circles))
            for c in circles[0, :]:
                result.append((int(c[0]), int(c[1]), int(c[2])))

        # === HoughCircles 结果内部去重 ===
        if len(result) > 1:
            result.sort(key=lambda x: -x[2])  # 按半径降序
            filtered = []
            for cx, cy, cr in result:
                dup = False
                for fx, fy, fr in filtered:
                    dist = np.sqrt((cx - fx)**2 + (cy - fy)**2)
                    if dist < min(cr, fr) * 1.0:
                        dup = True
                        break
                if not dup:
                    filtered.append((cx, cy, cr))
            result = filtered

        return result

    def _validate_hough_candidate(self, gray: np.ndarray, frame_bgr: np.ndarray,
                                   cx: int, cy: int, radius: int, table_mask: np.ndarray) -> bool:
        """
        对 HoughCircles 候选进行严格的形态学验证，排除桌布纹理假圆。
        验证项：
        1. 边缘梯度强度（球的边缘应有强梯度）
        2. 圆内 vs 圆外环形区域的对比度（球必须有别于背景）
        3. 圆内像素方差（桌布区域方差极低，球区域有光照纹理变化）
        返回 True 表示通过验证。
        """
        h, w = gray.shape[:2]
        r = max(radius, 4)

        # --- 验证1：边缘梯度强度（Sobel） ---
        y1 = max(0, cy - r)
        y2 = min(h, cy + r)
        x1 = max(0, cx - r)
        x2 = min(w, cx + r)
        if y2 <= y1 + 4 or x2 <= x1 + 4:
            return False

        ball_roi = gray[y1:y2, x1:x2]
        gx = cv2.Sobel(ball_roi, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(ball_roi, cv2.CV_32F, 0, 1, ksize=3)
        grad_mag = np.sqrt(gx**2 + gy**2)
        mean_grad = np.mean(grad_mag)
        if mean_grad < 7.0:  # 梯度太弱 → 桌布平坦区域假圆
            return False

        # --- 验证2：圆内 vs 圆外环形背景对比度 ---
        # 在增强后的 BGR 帧上做（排除光照噪声干扰）
        roi_bgr = frame_bgr[y1:y2, x1:x2]
        roi_h, roi_w = roi_bgr.shape[:2]
        roi_cy, roi_cx = roi_h // 2, roi_w // 2
        yy, xx = np.ogrid[:roi_h, :roi_w]
        dist_map = np.sqrt((xx - roi_cx)**2 + (yy - roi_cy)**2)

        # 圆内区域（半径 85% 以内，排除边缘模糊区）
        inner_mask = dist_map <= r * 0.85
        inner_pixels = roi_bgr[inner_mask]
        if len(inner_pixels) < 10:
            return False

        # 圆外环形背景（半径 110%~130%，确保取到桌面背景）
        bg_r = r + 6
        by1, by2 = max(0, cy - bg_r), min(h, cy + bg_r)
        bx1, bx2 = max(0, cx - bg_r), min(w, cx + bg_r)
        if by2 <= by1 or bx2 <= bx1:
            return False
        bg_roi = frame_bgr[by1:by2, bx1:bx2]
        bg_h2, bg_w2 = bg_roi.shape[:2]
        bg_cy2, bg_cx2 = bg_h2 // 2, bg_w2 // 2
        byy, bxx = np.ogrid[:bg_h2, :bg_w2]
        bg_dist = np.sqrt((bxx - bg_cx2)**2 + (byy - bg_cy2)**2)
        bg_ring_mask = (bg_dist > r * 1.1) & (bg_dist <= bg_r)
        bg_pixels = bg_roi[bg_ring_mask]
        if len(bg_pixels) < 15:
            return False

        # 比较圆内和背景的灰度均值差
        inner_gray = np.mean(cv2.cvtColor(inner_pixels.reshape(-1, 1, 3), cv2.COLOR_BGR2GRAY))
        bg_gray = np.mean(cv2.cvtColor(bg_pixels.reshape(-1, 1, 3), cv2.COLOR_BGR2GRAY))
        gray_diff = abs(inner_gray - bg_gray)
        if gray_diff < 12:  # 球和背景几乎一样 → 桌布假圆
            return False

        # --- 验证3：圆内像素方差（球有高光/阴影，桌布纹理方差低） ---
        inner_std = np.std(inner_gray) if isinstance(inner_gray, (int, float)) else np.std(
            cv2.cvtColor(inner_pixels.reshape(-1, 1, 3), cv2.COLOR_BGR2GRAY))
        if inner_std < 8.0:  # 方差极低 → 纯色桌布区域
            return False

        # --- 验证4：确保候选在桌面掩码内 ---
        if table_mask is not None and table_mask[cy, cx] == 0:
            return False

        return True

    def _validate_hough_snooker(self, gray: np.ndarray, frame_bgr: np.ndarray,
                                 cx: int, cy: int, radius: int, table_mask: np.ndarray) -> bool:
        """
        斯诺克模式下的宽松 HoughCircles 验证。
        斯诺克桌面上球与绿色背景对比度可能较低，需要放宽验证条件。
        """
        h, w = gray.shape[:2]
        r = max(radius, 4)

        y1 = max(0, cy - r)
        y2 = min(h, cy + r)
        x1 = max(0, cx - r)
        x2 = min(w, cx + r)
        if y2 <= y1 + 4 or x2 <= x1 + 4:
            return False

        # 验证1：圆内平均梯度（提高阈值减少桌布平坦区域假阳性）
        ball_roi = gray[y1:y2, x1:x2]
        gx = cv2.Sobel(ball_roi, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(ball_roi, cv2.CV_32F, 0, 1, ksize=3)
        grad_mag = np.sqrt(gx**2 + gy**2)
        mean_grad = np.mean(grad_mag)
        if mean_grad < 6.0:  # 从 3.5 提高到 6.0，排除桌布平坦区域
            return False

        # 验证2：圆内 vs 背景对比度（提高阈值）
        roi_h, roi_w = ball_roi.shape[:2]
        roi_cy, roi_cx = roi_h // 2, roi_w // 2
        yy, xx = np.ogrid[:roi_h, :roi_w]
        dist_map = np.sqrt((xx - roi_cx)**2 + (yy - roi_cy)**2)

        inner_mask = dist_map <= r * 0.80
        inner_pixels_gray = ball_roi[inner_mask]
        if len(inner_pixels_gray) < 10:
            return False

        # 圆外环形背景
        bg_r = r + 6
        by1, by2 = max(0, cy - bg_r), min(h, cy + bg_r)
        bx1, bx2 = max(0, cx - bg_r), min(w, cx + bg_r)
        if by2 <= by1 or bx2 <= bx1:
            return False
        bg_roi = gray[by1:by2, bx1:bx2]
        bg_h2, bg_w2 = bg_roi.shape[:2]
        bg_cy2, bg_cx2 = bg_h2 // 2, bg_w2 // 2
        byy, bxx = np.ogrid[:bg_h2, :bg_w2]
        bg_dist = np.sqrt((bxx - bg_cx2)**2 + (byy - bg_cy2)**2)
        bg_ring_mask = (bg_dist > r * 1.1) & (bg_dist <= bg_r)
        bg_pixels = bg_roi[bg_ring_mask]
        if len(bg_pixels) < 10:
            return False

        inner_mean = np.mean(inner_pixels_gray)
        bg_mean = np.mean(bg_pixels)
        gray_diff = abs(inner_mean - bg_mean)
        if gray_diff < 10:  # 从 5 提高到 10，排除与背景几乎相同的假圆
            return False

        # 验证3：圆内像素方差（提高阈值排除纯色桌布区域）
        inner_std = np.std(inner_pixels_gray)
        if inner_std < 6.0:  # 从 3.0 提高到 6.0
            return False

        # 验证4：在桌面掩码内
        if table_mask is not None and table_mask[cy, cx] == 0:
            return False

        return True

    def _is_near_pocket(self, cx: float, cy: float, radius: float,
                         pockets: List[Pocket], margin_ratio: float = 1.5) -> bool:
        """检查球是否距离已知袋口太近（袋口附近容易被误检为球）"""
        if not pockets:
            return False
        for p in pockets:
            dist = np.sqrt((cx - p.x)**2 + (cy - p.y)**2)
            # 球心距离袋口中心 < 袋口半径 * margin_ratio + 球半径
            threshold = p.radius * margin_ratio + radius
            if dist < threshold:
                return True
        return False

    def _is_skin_region(self, hsv: np.ndarray, cx: int, cy: int, radius: int,
                         frame_shape: tuple) -> bool:
        """
        检查候选圆形区域内肤色像素占比是否过高。
        肤色在 HSV 空间：H 0-28, S 30-210, V 45-235
        如果候选区域内肤色像素超过 40%，判定为人体部位误检，返回 True。
        
        ★ 修复：母球（白球）在暖光下 H 可能偏暖(0-20)与肤色H重叠，
        但母球 S 中位数很低（<40）。增加 S 中位数检查，避免误杀母球。
        """
        h, w = frame_shape[:2]
        r = max(radius, 5)
        y1, y2 = max(0, cy - r), min(h, cy + r)
        x1, x2 = max(0, cx - r), min(w, cx + r)
        if y2 <= y1 + 4 or x2 <= x1 + 4:
            return False

        # 取出候选圆形区域的 HSV 像素
        roi_hsv = hsv[y1:y2, x1:x2]
        roi_h2, roi_w2 = roi_hsv.shape[:2]
        roi_cy2, roi_cx2 = roi_h2 // 2, roi_w2 // 2
        yy, xx = np.ogrid[:roi_h2, :roi_w2]
        dist_map = np.sqrt((xx - roi_cx2)**2 + (yy - roi_cy2)**2)

        # 只取圆内区域（半径 90% 以内，排除边缘）
        inner_mask = dist_map <= r * 0.9
        inner_pixels = roi_hsv[inner_mask]
        if len(inner_pixels) < 15:
            return False

        # ★ 白球保护：如果圆内 S 中位数 < 40（低饱和度=白色特征），不是肤色
        median_s_region = np.median(inner_pixels[:, 1])
        if median_s_region < 40:
            return False

        # 肤色掩码
        skin_mask = (
            (inner_pixels[:, 0] >= self.SKIN_LOWER[0]) & (inner_pixels[:, 0] <= self.SKIN_UPPER[0]) &
            (inner_pixels[:, 1] >= self.SKIN_LOWER[1]) & (inner_pixels[:, 1] <= self.SKIN_UPPER[1]) &
            (inner_pixels[:, 2] >= self.SKIN_LOWER[2]) & (inner_pixels[:, 2] <= self.SKIN_UPPER[2])
        )
        skin_ratio = np.mean(skin_mask)
        
        # ★ 额外：衣物检测（宽范围肤色 + 衣物颜色检测）
        # 衣物特征：H 0-40 或 H 160-180，S 低到中，区域纹理粗糙（方差大）
        clothing_h_mask = ((inner_pixels[:, 0] <= 40) | (inner_pixels[:, 0] >= 160)) & \
                          (inner_pixels[:, 1] <= 150)
        clothing_ratio = np.mean(clothing_h_mask)
        
        # 区域 BGR 通道方差大 → 非均匀表面 → 可能是衣物
        if len(inner_pixels) > 20:
            inner_bgr = cv2.cvtColor(inner_pixels.reshape(-1, 1, 3), cv2.COLOR_HSV2BGR)
            bgr_std = np.std(inner_bgr) if len(inner_bgr) > 0 else 0
            # 高方差 + 高宽肤色占比 → 衣物/皮肤
            if bgr_std > 45 and (skin_ratio > 0.25 or clothing_ratio > 0.35):
                return True

        # 肤色像素占比 > 40% → 人体部位
        # ★ 收紧到 35% 以捕获更多肤色
        return skin_ratio > 0.35

    def detect(self, frame: np.ndarray, table_info: TableInfo) -> List[Ball]:
        """检测所有球：YOLO快速检测（若启用）或 HSV 分割 → 去重 → 袋口过滤"""
        
        # === 光照自适应预处理（YOLO模式下跳过CLAHE以加速） ===
        use_yolo = self._use_yolo and self._yolo_model is not None
        if use_yolo:
            enhanced = frame  # YOLO用原图，跳过CLAHE省 10-20ms
        else:
            enhanced = self._preprocess_frame(frame)
        hsv = cv2.cvtColor(enhanced, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(enhanced, cv2.COLOR_BGR2GRAY)
        table_mask = self._create_table_mask(enhanced, table_info)

        # === 获取袋口信息用于过滤假球 ===
        pockets = getattr(table_info, 'pockets', []) or []

        # === 动态调整 HSV 阈值 ===
        self._adjust_thresholds_for_lighting(hsv, table_mask)

        all_candidates = []  # (cx, cy, radius, color_name, color_hex, ball_type)
        all_positions = set()  # 用于去重的位置集合

        # === HoughCircles 辅助检测（YOLO跳过以加速） ===
        hough_circles = []
        if not use_yolo:
            hough_circles = self._hough_circle_detect(gray, table_mask, self.min_radius, self.max_radius)

        # ★ 斯诺克模式使用专属颜色范围，中式八球使用 COLOR_RANGES
        color_ranges = self.SNOOKER_COLOR_RANGES if self.game_type == "snooker" else self.COLOR_RANGES

        # === YOLO 快速检测（若启用，提前检测球体以加速后续颜色精修） ===
        # YOLO 在 HSV 分割之前运行，找到球体的边界框并加入候选列表
        # 如果 YOLO 检测到的候选足够（>=3个），跳过耗时的 HSV 颜色分割
        _yolo_candidates = 0
        if use_yolo:
            try:
                yolo_results = self._yolo_model(enhanced, verbose=False, imgsz=256)
                for result in yolo_results:
                    boxes = result.boxes
                    if boxes is None:
                        continue
                    for box in boxes:
                        if int(box.cls[0]) != 32 or float(box.conf[0]) < 0.30:
                            continue
                        x1, y1, x2, y2 = box.xyxy[0].tolist()
                        cx, cy = int((x1 + x2) / 2), int((y1 + y2) / 2)
                        w = x2 - x1
                        h2 = y2 - y1
                        # 过滤宽高比异常的（球接近1:1，手套/杆等长条形会被过滤）
                        aspect = max(w, h2) / max(min(w, h2), 1)
                        if aspect > 1.5:
                            continue
                        # 计算半径并检查范围
                        radius = int(min(w, h2) / 2)
                        if radius < self.min_radius or radius > self.max_radius:
                            continue
                        if pockets and self._is_near_pocket(float(cx), float(cy), float(radius), pockets, margin_ratio=0.6):
                            continue
                        # ★ 位置过滤：球心必须在桌面区域内
                        if table_mask is not None and table_mask.size > 0:
                            if 0 <= cy < table_mask.shape[0] and 0 <= cx < table_mask.shape[1]:
                                if table_mask[cy, cx] == 0:
                                    continue
                        # ★ 肤色过滤：检测候选区域是否包含肤色（手套/手部）
                        # 性能优化：使用全局 hsv 切片，避免每球 cvtColor
                        skin_h, skin_w = hsv.shape[:2]
                        sy1, sy2 = max(0, int(y1)), min(skin_h, int(y2))
                        sx1, sx2 = max(0, int(x1)), min(skin_w, int(x2))
                        if sy2 > sy1 and sx2 > sx1:
                            skin_hsv_slice = hsv[sy1:sy2, sx1:sx2]
                            # 肤色 HSV 范围（覆盖亚洲/欧洲肤色）
                            skin_mask = cv2.inRange(skin_hsv_slice, np.array([0, 15, 40]), np.array([50, 200, 255]))
                            skin_ratio = np.mean(skin_mask > 0)
                            if skin_ratio > 0.08:
                                continue
                        pos_key = (cx // 5, cy // 5)
                        if pos_key in all_positions:
                            continue
                        all_positions.add(pos_key)
                        all_candidates.append((cx, cy, radius, "待识别", "#888888", "unknown"))
                        _yolo_candidates += 1
                # === YOLO 事后过滤：基于所有候选球的半径中位数过滤异常 ===
                if len(all_candidates) >= 2:
                    radii = [c[2] for c in all_candidates]
                    median_r = np.median(radii)
                    q1 = np.percentile(radii, 25)
                    q3 = np.percentile(radii, 75)
                    iqr = q3 - q1
                    # 异常值：超过 Q3 + 1.5×IQR 或低于 Q1 - 1.5×IQR
                    upper = q3 + 1.5 * iqr
                    lower = max(q1 - 1.5 * iqr, 8)
                    # 额外：绝对上限（单球通常 < 28px）
                    upper = min(upper, 28)
                    filtered = []
                    for c in all_candidates:
                        if c[2] > upper or c[2] < lower:
                            all_positions.discard((c[0] // 5, c[1] // 5))
                            _yolo_candidates -= 1
                        else:
                            filtered.append(c)
                    all_candidates = filtered
            except Exception:
                pass  # YOLO 异常 → 回退到 HSV

        # === HSV 颜色分割 ===
        skip_hsv = (_yolo_candidates >= 6)  # YOLO检测到6个以上球就跳过HSV，提速显著
        # ★ 性能优化：形态学 kernel 在循环外预创建，避免每轮重建
        _morph_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        for lower, upper, color_name, color_hex, ball_type in color_ranges:
            if skip_hsv:
                continue  # YOLO已检测足够，跳过HSV循环

            # 动态调整阈值
            adj_lower, adj_upper = self._get_adjusted_range(lower, upper)

            # 创建该颜色的掩码
            color_mask = cv2.inRange(hsv, adj_lower, adj_upper)
            # 限制在桌面内
            color_mask = cv2.bitwise_and(color_mask, color_mask, mask=table_mask)

            # 形态学处理：开运算去噪 + 闭运算填充孔洞
            color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_OPEN, _morph_kernel, iterations=1)
            color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_CLOSE, _morph_kernel, iterations=2)

            contours, _ = cv2.findContours(color_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            for cnt in contours:
                area = cv2.contourArea(cnt)
                if area < self.min_area:
                    continue

                (x, y), radius = cv2.minEnclosingCircle(cnt)
                radius = int(radius)
                if radius < self.min_radius or radius > self.max_radius:
                    continue

                # === 袋口过滤：只排除球心在袋口内部的误检 ===
                # 真正的球（包括快进洞的球）球心不会在袋口中心内部
                # 改用更严格的 margin_ratio=0.6，只过滤球心几乎和袋口重叠的情况
                if pockets and self._is_near_pocket(float(x), float(y), float(radius), pockets, margin_ratio=0.6):
                    continue

                    # 圆形度检查（收紧：桌布纹理不可能高圆形度）
                    perimeter = cv2.arcLength(cnt, True) + 1e-6
                    circularity = 4 * np.pi * area / (perimeter * perimeter)
                    if circularity < 0.40:  # 从 0.55 放宽到 0.40，覆盖半色球半圆轮廓
                        continue

                # 宽高比检查
                rect = cv2.minAreaRect(cnt)
                w_rect, h_rect = rect[1]
                if min(w_rect, h_rect) < 1:
                    continue
                aspect = max(w_rect, h_rect) / min(w_rect, h_rect)
                if aspect > 2.2:
                    continue

                # === 凸度检查：桌布纹理通常是凹的或不规则，球是凸的 ===
                hull = cv2.convexHull(cnt)
                hull_area = cv2.contourArea(hull) + 1e-6
                solidity = area / hull_area
                if solidity < 0.70:  # 凹形轮廓直接排除
                    continue

                # === 肤色过滤：排除球员手部/身体误检 ===
                # 仅对可能与肤色重叠的颜色范围做检查（橙色、红色、粉色）
                skin_overlap_colors = {"橙球", "红球", "粉球", "黄球"}
                if color_name in skin_overlap_colors:
                    if self._is_skin_region(hsv, int(x), int(y), radius, frame.shape):
                        continue  # 肤色主导 → 排除

                # === 边缘梯度验证：球的边缘应有强梯度响应 ===
                cx, cy = int(x), int(y)
                # 取球心周围一小块区域的梯度强度
                edge_y1, edge_y2 = max(0, cy - radius // 2), min(gray.shape[0], cy + radius // 2)
                edge_x1, edge_x2 = max(0, cx - radius // 2), min(gray.shape[1], cx + radius // 2)
                if edge_y2 > edge_y1 and edge_x2 > edge_x1:
                    ball_roi_gray = gray[edge_y1:edge_y2, edge_x1:edge_x2]
                    # Sobel 梯度验证：球内应该有显著纹理/边缘变化
                    gx = cv2.Sobel(ball_roi_gray, cv2.CV_32F, 1, 0, ksize=3)
                    gy = cv2.Sobel(ball_roi_gray, cv2.CV_32F, 0, 1, ksize=3)
                    grad_mag = np.sqrt(gx**2 + gy**2)
                    # 桌布内部梯度极低，球因光照和纹理有较高梯度
                    if np.mean(grad_mag) < 6.0:
                        continue  # 梯度太弱 → 可能是桌布平坦区域
                pos_key = (cx // 5, cy // 5)  # 5 像素网格去重
                if pos_key in all_positions:
                    continue
                all_positions.add(pos_key)
                all_candidates.append((cx, cy, radius, color_name, color_hex, ball_type))

        # === 合并 HoughCircles 检测结果（补充 HSV 漏检的球） ===
        # 严格限制：只补充明显漏检的位置，且必须不在袋口附近
        for hx, hy, hr in hough_circles:
            pos_key = (hx // 5, hy // 5)
            if pos_key in all_positions:
                continue
            # 袋口过滤：只排除球心在袋口内部的误检
            if pockets and self._is_near_pocket(float(hx), float(hy), float(hr), pockets, margin_ratio=0.6):
                continue
            # 额外检查：确认该位置附近没有 HSV 检测到的球（容差 1.5 倍半径）
            near_hsv = False
            for cx, cy, cr, _, _, _ in all_candidates:
                if np.sqrt((hx - cx)**2 + (hy - cy)**2) < max(hr, cr) * 1.5:
                    near_hsv = True
                    break
            if near_hsv:
                continue

            # === 严格的形态学验证（HoughCircles 在桌布上极易产生假圆） ===
            if not self._validate_hough_candidate(gray, enhanced, hx, hy, hr, table_mask):
                continue

            all_positions.add(pos_key)
            all_candidates.append((hx, hy, hr, "待识别", "#888888", "unknown"))

        # 去重：重叠的球保留颜色分类更精确的
        final_candidates = self._deduplicate_candidates(all_candidates)

        all_balls = []
        for ball_id, (cx, cy, radius, color_name, color_hex, ball_type) in enumerate(final_candidates):
            # 基于球区域的实际像素颜色进行二次精细分类（使用增强帧）
            refined_name, refined_type, refined_conf = self._refine_ball_color(enhanced, cx, cy, radius, color_name, ball_type)
            all_balls.append(Ball(
                ball_id=ball_id,
                x=float(cx), y=float(cy), radius=float(radius),
                color_name=refined_name, color_hex=color_hex, ball_type=refined_type,
                confidence=refined_conf
            ))

        # --- 二次去重：基于最终球位置，排除重叠的球 ---
        all_balls = self._final_dedup_balls(all_balls)

        # ★ 斯诺克模式修正：
        if self.game_type == "snooker":
            snooker_color_names = {"黄球", "绿球", "棕球", "蓝球", "粉球", "黑球", "黑八"}
            for b in all_balls:
                # solid 类型的彩球 → color
                if b.ball_type == "solid" and any(c in (b.color_name or "") for c in snooker_color_names):
                    b.ball_type = "color"
                # ★ black 类型（黑八）→ color（斯诺克没有黑八，黑球是彩球）
                if b.ball_type == "black":
                    b.ball_type = "color"
                    if b.color_name in ("黑八",):
                        b.color_name = "黑球"
                        b.color_hex = "#101010"

        # --- 后处理：如果检测到多个"母球"，修正被误判的花色球 ---
        all_balls = self._fix_false_cue_balls(enhanced, all_balls)

        # --- 最终约束：场上最多只能有 1 颗母球 ---
        cue_balls_final = [b for b in all_balls if b.ball_type == "cue"]
        if len(cue_balls_final) > 1 and self._locked_cue_position is not None and self._cue_lock_frames >= 2:
            lx, ly = self._locked_cue_position
            best = min(cue_balls_final, key=lambda b: np.sqrt((b.x - lx)**2 + (b.y - ly)**2))
            for b in cue_balls_final:
                if b is not best:
                    real_type = self._detect_true_color_from_ring(enhanced, int(b.x), int(b.y), int(b.radius))
                    if real_type is None or real_type == "cue":
                        # ★ 斯诺克：假母球可能是红球被光照误判，默认降为 red
                        real_type = "red" if self.game_type == "snooker" else "stripe"
                    b.ball_type = real_type
                    b.color_name = self._type_to_name(real_type)
                    b.color_hex = self._type_to_hex(real_type)

        # --- 红球数量约束 ---
        all_balls = self._limit_red_balls(enhanced, all_balls)

        # --- 绿色球冲突解决：当多个球被标为绿球时，只保留最可信的1颗 ---
        all_balls = self._resolve_green_conflicts(enhanced, all_balls)

        # --- 黄色球冲突解决：当多个球被标为黄球时，只保留最可信的1颗 ---
        all_balls = self._resolve_yellow_conflicts(enhanced, all_balls)

        # --- 红色球冲突解决：当多个球被标为红球时，只保留最可信的2颗 ---
        all_balls = self._resolve_red_conflicts(enhanced, all_balls)

        # --- 低置信度球标注为"待识别" ---
        all_balls = self._mark_uncertain_balls(enhanced, all_balls)

        # === 时序稳定：用上一帧颜色修正当前低置信度球 ===
        all_balls = self._temporal_tracking(all_balls)


        # === 最终过滤：排除球桌外的检测 ===
        # 使用 table_corners 做边界检查，但只排除明显在桌外的球
        # ★ 不再内缩：贴库球和快进洞的球都应该保留
        if table_info.table_corners and len(table_info.table_corners) >= 4:
            corners = np.array(table_info.table_corners, dtype=np.int32)
            
            filtered_balls = []
            for b in all_balls:
                # ★ 只检查球心是否在桌面内（使用原始 corners，不内缩）
                # 用 measureDist=True 获取带符号距离，容忍小幅度越界
                dist = cv2.pointPolygonTest(corners, (float(b.x), float(b.y)), measureDist=True)
                # 球心在桌面外超过球半径的 0.8 倍才排除（贴库球圆心可能略偏外）
                if dist < -b.radius * 0.8:
                    continue
                # 球的半径不能超过桌面短边的 12%（排除异常大的误检）
                table_short_edge = min(table_info.table_width, table_info.table_height)
                if table_short_edge > 0 and b.radius > table_short_edge * 0.12:
                    continue
                filtered_balls.append(b)
            all_balls = filtered_balls

        # === 最终：基于所有球半径的统计过滤，排除异常大小 ===
        # 在返回前统一检查，过滤过大（手套）或过小的噪声
        if len(all_balls) >= 2:
            radii = [b.radius for b in all_balls]
            median_r = np.median(radii)
            q1 = np.percentile(radii, 25)
            q3 = np.percentile(radii, 75)
            iqr = q3 - q1
            # 异常值边界：Q1 - 1.5×IQR 到 Q3 + 1.5×IQR
            lower = max(q1 - 1.5 * iqr, median_r * 0.6)
            upper = min(q3 + 1.5 * iqr, median_r * 1.4)
            # 额外收紧：绝对上限不超过 28px（正常球通常 18-26px）
            upper = min(upper, 28)
            all_balls = [b for b in all_balls if lower <= b.radius <= upper]

        return all_balls

    # ================================================================
    # 记忆追踪模式：初始化记忆管理（已废弃，保留兼容）
    # ================================================================

    def _match_init_balls_to_memory(self, balls: List[Ball]) -> List[Ball]:
        """
        初始化阶段：用位置匹配将当前帧的球与已有 _ball_memory 关联。
        
        核心问题：enumerate 产生的临时 ball_id 在不同帧之间不一致，
        导致同一颗球被当作不同 ID 记录，投票分散。
        
        修复策略：基于位置最近邻匹配，将当前帧的球映射到稳定的 memory_id。
        第一帧直接分配新 ID；后续帧用匈牙利匹配找对应关系。
        """
        if not balls:
            return balls
        
        if not self._ball_memory:
            # 第一帧初始化：按位置分配稳定的 memory_id
            for i, b in enumerate(balls):
                tid = i  # 第一帧直接按顺序，后续帧会用位置匹配修正
                b.ball_id = tid
            return balls
        
        # 后续帧：用位置匹配关联已有记忆
        memory_items = list(self._ball_memory.items())  # [(tid, mem_info), ...]
        curr_positions = [(b.x, b.y) for b in balls]
        
        # 构建距离矩阵
        match_pairs = []
        for ci, (cx, cy) in enumerate(curr_positions):
            for tid, mem in memory_items:
                # 使用记忆中的平均位置
                positions = mem.get("positions", [])
                if not positions:
                    continue
                avg_x = np.mean([p[0] for p in positions])
                avg_y = np.mean([p[1] for p in positions])
                dist = np.sqrt((cx - avg_x)**2 + (cy - avg_y)**2)
                match_pairs.append((dist, ci, tid))
        
        match_pairs.sort(key=lambda x: x[0])
        
        used_curr = set()
        used_mem = set()
        matched_count = 0
        
        for dist, ci, tid in match_pairs:
            if ci in used_curr or tid in used_mem:
                continue
            # 初始化阶段匹配距离阈值：50像素（球通常不会大幅移动）
            if dist < 50:
                used_curr.add(ci)
                used_mem.add(tid)
                balls[ci].ball_id = tid
                matched_count += 1
        
        # 未匹配的球：分配新的稳定 ID（从当前最大 ID+1 开始）
        if matched_count < len(balls):
            max_id = max(self._ball_memory.keys()) if self._ball_memory else -1
            next_id = max_id + 1
            for ci in range(len(balls)):
                if ci not in used_curr:
                    balls[ci].ball_id = next_id
                    next_id += 1
        
        return balls

    def _accumulate_init_memory(self, balls: List[Ball]):
        """初始化阶段：累积每帧的检测结果进行投票（ball_id 已由 _match_init_balls_to_memory 统一）"""
        for b in balls:
            tid = b.ball_id
            if tid not in self._init_votes:
                self._init_votes[tid] = {}
            key = (b.color_name, b.color_hex, b.ball_type)
            self._init_votes[tid][key] = self._init_votes[tid].get(key, 0) + 1
            # 保存位置
            if tid not in self._ball_memory:
                self._ball_memory[tid] = {
                    "positions": [(b.x, b.y)],
                    "radius": b.radius,
                    "confidence": b.confidence
                }
            else:
                self._ball_memory[tid]["positions"].append((b.x, b.y))
                self._ball_memory[tid]["radius"] = b.radius
                self._ball_memory[tid]["confidence"] = max(
                    self._ball_memory[tid]["confidence"], b.confidence
                )

    def _lock_memory(self):
        """锁定记忆：从多帧投票中确定每颗球的最终颜色，并切换状态机到追踪模式
        
        质量过滤策略（解决初始帧误检导致记忆污染）：
        1. 最少出现帧数：球必须在至少 min_frames 帧中被检测到（默认 60% 的初始化帧）
        2. 颜色投票一致性：得票最高颜色必须占多数（>= 60%）
        3. 位置稳定性：球的位置方差不能太大（排除手臂/衣物晃动误检）
        4. 红球数量合理性：斯诺克红球通常在 10-15 颗之间
        """
        min_frames = max(2, int(self._init_frames_count * 0.3))  # 至少 30% 的帧中出现
        min_color_agree = 0.5  # 颜色投票一致性阈值（放宽，避免少量帧时误过滤）
        
        final_memory = {}
        red_balls_memory = []
        rejected_count = 0
        
        for tid, votes in self._init_votes.items():
            if not votes:
                continue
            
            total_votes = sum(votes.values())
            
            # 过滤1：最少出现帧数
            if total_votes < min_frames:
                rejected_count += 1
                continue
            
            # 取投票最多的颜色
            best_key = max(votes, key=votes.get)
            color_name, color_hex, ball_type = best_key
            conf = votes[best_key] / total_votes if total_votes > 0 else 0.5
            
            # 过滤2：颜色投票一致性（排除颜色闪烁的假球）
            if conf < min_color_agree:
                rejected_count += 1
                continue
            
            mem_info = self._ball_memory.get(tid, {})
            positions = mem_info.get("positions", [])
            
            # 过滤3：位置稳定性检查
            if len(positions) >= 2:
                xs = [p[0] for p in positions]
                ys = [p[1] for p in positions]
                std_x = np.std(xs)
                std_y = np.std(ys)
                # 位置方差过大（>30像素）= 可能是手臂/衣物晃动，不是静止的球
                if std_x > 30 or std_y > 30:
                    rejected_count += 1
                    continue
            
            avg_x = np.mean([p[0] for p in positions]) if positions else 0
            avg_y = np.mean([p[1] for p in positions]) if positions else 0
            
            entry = {
                "color_name": color_name,
                "color_hex": color_hex,
                "ball_type": ball_type,
                "confidence": conf,
                "init_x": avg_x,
                "init_y": avg_y,
                "radius": mem_info.get("radius", 12),
                "track_id": tid
            }
            
            # 红球单独收集用于排序编号
            if ball_type == "red":
                red_balls_memory.append((tid, avg_x, avg_y, entry))
            elif ball_type in ("black", "color") and color_name in ("黑球", "黑八"):
                # 黑球暂存，后续检查是否过多
                final_memory[tid] = entry
            else:
                final_memory[tid] = entry
        
        # ★ 斯诺克黑球修正：暗光下红球暗面常被误判为黑球
        # 斯诺克只有1颗黑球（7分），如果黑球>1，将多余的转为红球
        if self.game_type == "snooker":
            black_ids = [tid for tid, mem in final_memory.items() 
                        if mem.get("ball_type") in ("black", "color") and mem.get("color_name") in ("黑球", "黑八")]
            if len(black_ids) > 1:
                # 保留置信度最高的1颗作为真黑球，其余转红球
                black_ids.sort(key=lambda tid: final_memory[tid]["confidence"], reverse=True)
                for tid in black_ids[1:]:
                    mem = final_memory[tid]
                    mem["ball_type"] = "red"
                    mem["color_name"] = "红球"
                    mem["color_hex"] = "#D03030"
                    red_balls_memory.append((tid, mem["init_x"], mem["init_y"], mem))
                    # 从 final_memory 移到 red_balls_memory（避免重复）
                # 移除已转红球的黑球条目
                for tid in black_ids[1:]:
                    del final_memory[tid]
                # 真正黑球保留
                true_black_tid = black_ids[0]
                print(f"  [黑球修正] 保留1颗真黑球(#{true_black_tid})，{len(black_ids)-1}颗暗球转为红球")
        
        # 过滤4：红球数量合理性检查（斯诺克应该有 10-15 颗红球在桌上）
        if self.game_type == "snooker" and len(red_balls_memory) > 18:
            print(f"  [记忆过滤] 红球过多({len(red_balls_memory)})，保留最可信的15颗")
            red_balls_memory.sort(key=lambda x: x[3]["confidence"], reverse=True)
            red_balls_memory = red_balls_memory[:15]
        
        # 红球按位置排序编号 R1~R15（先按y从上到下，再按x从左到右）
        if red_balls_memory:
            red_balls_memory.sort(key=lambda x: (x[2], x[1]))
            for idx, (tid, _, _, entry) in enumerate(red_balls_memory):
                entry["red_number"] = idx + 1
                entry["color_name"] = f"红球R{idx + 1}"
                final_memory[tid] = entry
        
        self._ball_memory = final_memory
        
        # ★ 统一在此处切换状态机
        self._memory_locked = True
        self._memory_phase = "tracking"
        
        # 打印记忆摘要
        ball_summary = []
        for tid, mem in sorted(final_memory.items()):
            ball_summary.append(f"#{tid}={mem['color_name']}({mem['ball_type']},conf={mem['confidence']:.1f})")
        print(f"  [记忆锁定] {len(final_memory)} 颗球（{self._init_frames_count}帧初始化，过滤{rejected_count}个假球），进入纯追踪模式:")
        for s in ball_summary:
            print(f"    {s}")
        
        # 检查记忆质量
        if len(final_memory) < 5:
            print(f"  [WARN] 记忆球数过少({len(final_memory)})，追踪效果可能不佳")

    # ================================================================
    # 追踪阶段：纯位置检测 + 记忆匹配
    # ================================================================

    def _detect_tracking_phase(self, frame: np.ndarray, table_info: TableInfo) -> List[Ball]:
        """
        追踪阶段：只做纯位置检测（圆形检测），不做颜色识别，
        通过匈牙利匹配将检测到的位置与记忆中的球关联。
        """
        # === 降分辨率 ===
        h_orig, w_orig = frame.shape[:2]
        scale = 1.0
        if max(h_orig, w_orig) > 960:
            scale = 960.0 / max(h_orig, w_orig)
            new_w = int(w_orig * scale)
            new_h = int(h_orig * scale)
            frame = cv2.resize(frame, (new_w, new_h))
            if table_info.table_corners:
                table_info.table_corners = [
                    (int(c[0] * scale), int(c[1] * scale)) for c in table_info.table_corners
                ]
            if table_info.table_center[0] > 0:
                table_info.table_center = (
                    table_info.table_center[0] * scale, table_info.table_center[1] * scale
                )
            table_info.table_width *= scale
            table_info.table_height *= scale
            pockets_orig = getattr(table_info, 'pockets', []) or []
            for p in pockets_orig:
                p.x *= scale
                p.y *= scale
                p.radius *= scale

        enhanced = self._preprocess_frame(frame)
        gray = cv2.cvtColor(enhanced, cv2.COLOR_BGR2GRAY)
        table_mask = self._create_table_mask(enhanced, table_info)
        pockets = getattr(table_info, 'pockets', []) or []

        # 缩放半径参数
        min_r = max(5, int(8 * scale))
        max_r = min(60, int(45 * scale))
        min_area = max(30, int(100 * scale * scale))

        # === 增强纯位置检测 ===
        # 策略：多掩码组合 + 多尺度 HoughCircles + 形态学自适应
        hsv = cv2.cvtColor(enhanced, cv2.COLOR_BGR2HSV)
        
        # ★ 光照评估：判断当前帧亮度
        table_region = hsv[table_mask > 0] if table_mask is not None and cv2.countNonZero(table_mask) > 100 else None
        if table_region is not None and len(table_region) > 100:
            median_v = np.median(table_region[:, 2])
            is_dark_scene = median_v < 95  # 暗光场景
            is_very_dark = median_v < 65
        else:
            is_dark_scene = False
            is_very_dark = False
        
        # 1. 高亮区域掩码
        highlight_mask = cv2.inRange(hsv, np.array([0, 0, 60]), np.array([180, 255, 255]))
        highlight_mask = cv2.bitwise_and(highlight_mask, highlight_mask, mask=table_mask)
        
        # 2. 非绿色区域掩码（排除绿色桌布）
        non_green_mask = cv2.bitwise_not(
            cv2.inRange(hsv, np.array([35, 30, 20]), np.array([92, 255, 255]))
        )
        non_green_mask = cv2.bitwise_and(non_green_mask, non_green_mask, mask=table_mask)
        
        # 3. ★ 暗光专用：边缘增强掩码（利用 Sobel 梯度检测球的轮廓边缘）
        #    球的边缘在暗光下仍有梯度响应，不受颜色漂移影响
        edge_mask = None
        if is_dark_scene:
            # Sobel 梯度幅值
            gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
            grad_mag = np.sqrt(gx**2 + gy**2)
            # 归一化
            grad_mag = np.clip(grad_mag, 0, 255).astype(np.uint8)
            _, edge_mask = cv2.threshold(grad_mag, 12, 255, cv2.THRESH_BINARY)
            if table_mask is not None:
                edge_mask = cv2.bitwise_and(edge_mask, edge_mask, mask=table_mask)
            # 闭运算连接断裂边缘
            kernel_e = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
            edge_mask = cv2.morphologyEx(edge_mask, cv2.MORPH_CLOSE, kernel_e, iterations=1)
        
        # 4. 合并掩码
        if edge_mask is not None:
            combined_mask = cv2.bitwise_or(highlight_mask, non_green_mask)
            combined_mask = cv2.bitwise_or(combined_mask, edge_mask)
        else:
            combined_mask = cv2.bitwise_or(highlight_mask, non_green_mask)
        
        # 形态学处理
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        combined_mask = cv2.morphologyEx(combined_mask, cv2.MORPH_OPEN, kernel, iterations=1)
        combined_mask = cv2.morphologyEx(combined_mask, cv2.MORPH_CLOSE, kernel, iterations=1)
        
        # 轮廓检测
        contours, _ = cv2.findContours(combined_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        # ★ 多尺度 HoughCircles：暗光场景用更宽松的参数
        detected_positions = []  # [(cx, cy, radius), ...]
        
        hough_configs = [
            # (dp, minDist, param1, param2, minR, maxR)
            (1.2, 16, 35, 14, min_r, max_r),     # 标准
        ]
        if is_dark_scene:
            # 暗光场景增加极宽松检测
            hough_configs.append((1.2, 12, 30, 10, min(4, min_r), max_r))
        if is_very_dark:
            # 极暗场景再增加一组
            hough_configs.append((1.5, 10, 25, 8, min(3, min_r), max_r))
        
        all_hough_circles = []
        for dp, mdist, p1, p2, mr, xr in hough_configs:
            circles = cv2.HoughCircles(
                gray, cv2.HOUGH_GRADIENT, dp=dp, minDist=mdist,
                param1=p1, param2=p2, minRadius=mr, maxRadius=xr
            )
            if circles is not None:
                for c in circles[0]:
                    all_hough_circles.append((float(c[0]), float(c[1]), float(c[2])))
        
        # Hough 结果去重
        if all_hough_circles:
            all_hough_circles = self._dedup_positions(all_hough_circles)
        
        # 从轮廓收集位置
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < min_area:
                continue
            (x, y), radius = cv2.minEnclosingCircle(cnt)
            radius = int(radius)
            if radius < min_r or radius > max_r:
                continue
            if pockets and self._is_near_pocket(float(x), float(y), float(radius), pockets):
                continue
            perimeter = cv2.arcLength(cnt, True) + 1e-6
            circularity = 4 * np.pi * area / (perimeter * perimeter)
            # ★ 暗光放宽圆形度
            circ_threshold = 0.40 if is_dark_scene else 0.50
            if circularity < circ_threshold:
                continue
            rect = cv2.minAreaRect(cnt)
            w_rect, h_rect = rect[1]
            if min(w_rect, h_rect) < 1:
                continue
            aspect_threshold = 2.8 if is_dark_scene else 2.5
            if max(w_rect, h_rect) / min(w_rect, h_rect) > aspect_threshold:
                continue
            hull = cv2.convexHull(cnt)
            hull_area = cv2.contourArea(hull) + 1e-6
            solidity_threshold = 0.58 if is_dark_scene else 0.65
            if area / hull_area < solidity_threshold:
                continue
            detected_positions.append((float(x), float(y), float(radius)))
        
        # 从 HoughCircles 补充
        for hx, hy, hr in all_hough_circles:
            if hr < min_r or hr > max_r:
                continue
            if pockets and self._is_near_pocket(float(hx), float(hy), float(hr), pockets, margin_ratio=0.6):
                continue
            dup = False
            for dx, dy, dr in detected_positions:
                if np.sqrt((hx - dx)**2 + (hy - dy)**2) < min(dr, hr) * 0.7:
                    dup = True
                    break
            if not dup:
                detected_positions.append((float(hx), float(hy), float(hr)))
        
        # 去重
        detected_positions = self._dedup_positions(detected_positions)

        # === 匈牙利匹配：将检测位置与记忆中的球关联 ===
        memory_items = list(self._ball_memory.items())
        if not memory_items:
            return []

        # 使用时序轨迹预测位置（卡尔曼简化：用最近2帧的速度外推）
        predicted_positions = {}
        for tid, mem in memory_items:
            if tid in self._track_history and len(self._track_history[tid]) >= 2:
                hist = self._track_history[tid]
                # 取最近2个有效位置
                recent = [p for p in hist[-5:] if isinstance(p, tuple) and len(p) == 2]
                if len(recent) >= 2:
                    dx = recent[-1][0] - recent[-2][0]
                    dy = recent[-1][1] - recent[-2][1]
                    pred_x = recent[-1][0] + dx * 0.5  # 半速外推
                    pred_y = recent[-1][1] + dy * 0.5
                else:
                    pred_x, pred_y = recent[-1] if recent else (mem["init_x"] * scale, mem["init_y"] * scale)
            else:
                pred_x = mem["init_x"] * scale
                pred_y = mem["init_y"] * scale
            predicted_positions[tid] = (pred_x, pred_y)

        # 构建距离矩阵
        match_pairs = []
        for di, (dx, dy, dr) in enumerate(detected_positions):
            for tid, mem in memory_items:
                px, py = predicted_positions[tid]
                dist = np.sqrt((dx - px)**2 + (dy - py)**2)
                match_pairs.append((dist, di, tid))

        match_pairs.sort(key=lambda x: x[0])

        used_det = set()
        used_mem = set()
        matched_balls = []

        for dist, di, tid in match_pairs:
            if di in used_det or tid in used_mem:
                continue
            max_dist = 80 * scale  # 追踪阶段放宽匹配距离
            if dist < max_dist:
                used_det.add(di)
                used_mem.add(tid)
                mem = self._ball_memory[tid]
                dx, dy, dr = detected_positions[di]

                # 更新轨迹
                if tid not in self._track_history:
                    self._track_history[tid] = []
                self._track_history[tid].append((dx, dy))
                if len(self._track_history[tid]) > 30:
                    self._track_history[tid].pop(0)

                # 用记忆中的颜色信息创建 Ball
                matched_balls.append(Ball(
                    ball_id=tid,
                    x=float(dx), y=float(dy), radius=float(dr),
                    color_name=mem["color_name"],
                    color_hex=mem["color_hex"],
                    ball_type=mem["ball_type"],
                    confidence=mem["confidence"] * 0.9  # 追踪阶段略降置信度
                ))

        # 未匹配的记忆球：保留但不输出（球可能被遮挡）
        # 更新丢失计数
        for tid in self._ball_memory:
            if tid not in used_mem:
                self._track_lost_count[tid] = self._track_lost_count.get(tid, 0) + 1
            else:
                self._track_lost_count[tid] = 0

        # 清理长期丢失的轨迹
        for tid in list(self._track_lost_count.keys()):
            if self._track_lost_count.get(tid, 0) > self._track_max_age * 3:
                self._track_lost_count.pop(tid, None)
                self._track_history.pop(tid, None)

        # === 最终过滤：排除球桌外的检测 ===
        # ★ 不再内缩：贴库球和快进洞的球都应该保留
        if table_info.table_corners and len(table_info.table_corners) >= 4:
            corners = np.array(table_info.table_corners, dtype=np.int32)
            filtered = []
            for b in matched_balls:
                # 只检查球心是否明显在桌面外（使用原始 corners）
                dist = cv2.pointPolygonTest(corners, (float(b.x), float(b.y)), measureDist=True)
                if dist < -b.radius * 0.8:
                    continue
                table_short_edge = min(table_info.table_width, table_info.table_height)
                if table_short_edge > 0 and b.radius > table_short_edge * 0.12:
                    continue
                filtered.append(b)
            matched_balls = filtered

        # === 恢复坐标 ===
        if scale < 1.0:
            inv_scale = 1.0 / scale
            for b in matched_balls:
                b.x = b.x * inv_scale
                b.y = b.y * inv_scale
                b.radius = b.radius * inv_scale
            if table_info.table_corners:
                table_info.table_corners = [
                    (int(c[0] * inv_scale), int(c[1] * inv_scale)) for c in table_info.table_corners
                ]
            if table_info.table_center[0] > 0:
                table_info.table_center = (
                    table_info.table_center[0] * inv_scale, table_info.table_center[1] * inv_scale
                )
            table_info.table_width *= inv_scale
            table_info.table_height *= inv_scale
            for p in pockets:
                p.x = p.x * inv_scale
                p.y = p.y * inv_scale
                p.radius = p.radius * inv_scale

        return matched_balls

    def _classify_by_bgr(self, frame: np.ndarray, cx: int, cy: int, radius: int) -> Tuple[str, str]:
        """
        基于 BGR 通道比值做快速颜色分类（用于暗光场景下 HSV 失效时的兜底）。
        
        斯诺克球 BGR 特征（绿色桌布背景下）：
        - 红球：R >> G, R >> B  (R主导)
        - 黄球：R≈G >> B       (红绿均衡，蓝低)
        - 绿球：G >> R, G >> B  (G主导)
        - 棕球：R > G > B      (三通道递减)
        - 蓝球：B >> R, B >> G  (B主导)
        - 粉球：R > B > G      (红蓝突出)
        - 黑球：R≈G≈B, 全低    (三通道均衡低值)
        - 白球：R≈G≈B, 全高    (三通道均衡高值)
        """
        h, w = frame.shape[:2]
        r = max(radius, 3)
        y1, y2 = max(0, cy - r), min(h, cy + r)
        x1, x2 = max(0, cx - r), min(w, cx + r)
        if y2 <= y1 or x2 <= x1:
            return "待识别", "red"
        
        roi = frame[y1:y2, x1:x2]
        if roi.size == 0:
            return "待识别", "red"
        
        b_med = np.median(roi[:, :, 0])
        g_med = np.median(roi[:, :, 1])
        r_med = np.median(roi[:, :, 2])
        
        total = b_med + g_med + r_med + 1e-6
        r_pct = r_med / total
        g_pct = g_med / total
        b_pct = b_med / total
        brightness = total / 3
        
        # ★ 关键区分：暗光红球 vs 真黑球
        # 暗光红球：R 通道仍然稍高于 G/B（即使绝对值低）
        # 真黑球：三通道几乎完全相等
        is_dark = brightness < 50
        if is_dark:
            max_rgb = max(r_med, g_med, b_med)
            min_rgb = min(r_med, g_med, b_med)
            channel_spread = max_rgb - min_rgb
            
            # 三通道接近 → 真黑球
            if channel_spread < 8:
                return "黑球", "color"
            # R 主导 → 暗光红球
            if r_med > g_med + 3 and r_med > b_med + 3:
                return "红球", "red"
            # B 主导 → 暗光蓝球
            if b_med > r_med + 3 and b_med > g_med + 3:
                return "蓝球", "color"
            # 默认暗球 → 黑球
            return "黑球", "color"
        
        # 亮球 → 白球
        if brightness > 180 and abs(r_pct - g_pct) < 0.05 and abs(g_pct - b_pct) < 0.05:
            return "白球(母球)", "cue"
        
        # 红色主导 (R > G+20 且 R > B+20)
        if r_med > g_med + 20 and r_med > b_med + 20:
            return "红球", "red"
        
        # 绿色主导 (G > R+15 且 G > B+15)
        if g_med > r_med + 15 and g_med > b_med + 15:
            return "绿球", "color"
        
        # 蓝色主导
        if b_med > r_med + 15 and b_med > g_med + 15:
            return "蓝球", "color"
        
        # 黄色 (R≈G, 都远大于B)
        if abs(r_med - g_med) < 25 and r_med > b_med + 20 and g_med > b_med + 20:
            return "黄球", "color"
        
        # 棕色 (R > G > B, R与G差距不大)
        if r_med > g_med > b_med and r_med - g_med < 40:
            return "棕球", "color"
        
        # 粉色 (R高, B中, G低)
        if r_med > b_med > g_med and r_med - g_med > 20:
            return "粉球", "color"
        
        # 默认：根据主导通道判断
        if r_pct > 0.38:
            return "红球", "red"
        if g_pct > 0.38:
            return "绿球", "color"
        
        return "待识别", "red"

    def _dedup_positions(self, positions: List[Tuple[float, float, float]]) -> List[Tuple[float, float, float]]:
        """对检测到的位置去重"""
        if len(positions) <= 1:
            return positions
        result = []
        positions_sorted = sorted(positions, key=lambda p: p[2], reverse=True)
        for px, py, pr in positions_sorted:
            dup = False
            for rx, ry, rr in result:
                if np.sqrt((px - rx)**2 + (py - ry)**2) < min(pr, rr) * 0.7:
                    dup = True
                    break
            if not dup:
                result.append((px, py, pr))
        return result

    def _temporal_tracking(self, current_balls: List[Ball]) -> List[Ball]:
        """
        ★ 轻量时序稳定器（O(n)，替代原 O(n×m) 贪心匹配）：
        1. 用上一帧高置信度颜色覆盖当前帧的低置信度/待识别球（减少颜色闪烁）
        2. 空间哈希快速定位：grid=30px，同格内视为同一颗球
        ★ 不再跟踪 ball_id 和丢失球（大幅降低开销）
        """
        if not current_balls:
            # 清空缓存，跳过
            self._prev_color_cache = {}
            return current_balls

        # 初始化空间哈希缓存
        if not hasattr(self, '_prev_color_cache'):
            self._prev_color_cache = {}

        grid = 30  # 空间哈希格大小：30px 内的球视为同一颗

        for b in current_balls:
            # 对当前低置信度或待识别的球，尝试从上一帧缓存恢复颜色
            if b.confidence < 0.35 or b.color_name == "待识别":
                # 搜索当前球位置周围 3×3 格内的历史颜色
                best_conf = 0.45  # 最低置信度阈值
                best_color = None
                bx, by = int(b.x), int(b.y)
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        key = (bx // grid + dx, by // grid + dy)
                        cached = self._prev_color_cache.get(key)
                        if cached:
                            hist_name, hist_hex, hist_type, hist_conf = cached
                            if hist_conf > best_conf:
                                best_conf = hist_conf
                                best_color = (hist_name, hist_hex, hist_type, hist_conf)
                if best_color:
                    b.color_name, b.color_hex, b.ball_type = best_color[0], best_color[1], best_color[2]
                    b.confidence = best_color[3] * 0.80

        # 更新缓存：当前位置 + 高置信度颜色 → 存入空间哈希
        self._prev_color_cache.clear()
        for b in current_balls:
            if b.confidence >= 0.35 and b.color_name != "待识别":
                key = (int(b.x) // grid, int(b.y) // grid)
                self._prev_color_cache[key] = (b.color_name, b.color_hex, b.ball_type, b.confidence)

        return current_balls

    def _fix_false_cue_balls(self, frame: np.ndarray, balls: List[Ball]) -> List[Ball]:
        """
        当检测到多个 cue（母球）时，将多余的"母球"修正为其实际颜色。
        花色球白色面朝上时可能被误判为母球。
        
        使用统一的 _score_cue_ball 评分模型替代分散的判定逻辑。
        
        优先级：
        1. 评分最高的球 > 其他球
        2. 靠近上一帧母球位置的 > 远离的（跨帧追踪）
        3. 边缘颜色判断（边缘有色 → 花色球）
        """
        cue_balls = [(i, b) for i, b in enumerate(balls) if b.ball_type == "cue"]
        
        # 维护跨帧锁定状态
        def _update_lock(ball, increment=True):
            if increment:
                self._locked_cue_position = (ball.x, ball.y)
                self._locked_cue_radius = ball.radius
                self._cue_lock_frames = min(self._cue_lock_frames + 1, 300)
            else:
                self._cue_lock_frames = max(self._cue_lock_frames - 1, 0)
                if self._cue_lock_frames <= 0:
                    self._locked_cue_position = None
                    self._locked_cue_radius = None
        
        def _mark_as_stripe(b, preserve_color=False):
            # ★ 保留具体颜色名，只修改类型为花球
            if preserve_color and b.color_name and b.color_name not in (
                "白球(母球)", "黑八", "待识别", "花色球", "全色球"
            ):
                # 保留具体颜色，只改类型
                b.ball_type = "stripe"
                return
            # 斯诺克模式：假母球可能是红球被光照误判
            if self.game_type == "snooker":
                b.ball_type = "red"
                b.color_name = "红球"
                b.color_hex = "#D03030"
            else:
                b.ball_type = "stripe"
                b.color_name = self._type_to_name("stripe")
                b.color_hex = self._type_to_hex("stripe")
        
        def _compute_cue_score_for_ball(b):
            """为单个 Ball 对象计算母球评分"""
            h, w = frame.shape[:2]
            r = int(b.radius)
            y1, y2 = max(0, int(b.y) - r), min(h, int(b.y) + r)
            x1, x2 = max(0, int(b.x) - r), min(w, int(b.x) + r)
            if y2 <= y1 or x2 <= x1:
                return 0.0
            roi = frame[y1:y2, x1:x2]
            roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
            ball_h, ball_w = roi_hsv.shape[:2]
            ball_cx, ball_cy = ball_w // 2, ball_h // 2
            yy, xx = np.ogrid[:ball_h, :ball_w]
            dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)
            has_red_dots = self._has_cue_red_dots(frame, int(b.x), int(b.y), r,
                                                   roi_hsv=roi_hsv, dist_from_center=dist)
            is_stripe, _, hwhc, hwhc_strong = self._has_white_band(
                frame, int(b.x), int(b.y), r, roi_hsv=roi_hsv, dist=dist)
            return self._score_cue_ball(roi_hsv, roi, dist, r,
                                        has_red_dots, is_stripe, hwhc, hwhc_strong)
        
        if len(cue_balls) == 0:
            # 本帧没检测到母球，递减锁定帧数
            _update_lock(None, increment=False)
            return balls
        
        if len(cue_balls) == 1:
            # 只有1个母球候选：用评分模型验证
            idx, cb = cue_balls[0]
            cue_score = _compute_cue_score_for_ball(cb)
            
            if cue_score >= 0.50:
                # ★ 新增：检查是否附近有其他全色球（可能是花球的彩色面）
                # 如果附近有同色或不同色的全色球在相近位置，说明这个"母球"可能是花球的白色面
                nearby_solid = False
                if self._locked_cue_position is not None:
                    lx, ly = self._locked_cue_position
                    dist_to_lock = np.sqrt((cb.x - lx)**2 + (cb.y - ly)**2)
                    max_move = self._locked_cue_radius * 2.5 if self._locked_cue_radius else 50
                    if dist_to_lock > max_move:
                        # 远离锁定位置 → 很可能是假母球
                        nearby_solid = True
                # 检查其他球中是否有与这个"母球"位置相近的全色球
                for other_b in balls:
                    if other_b is cb:
                        continue
                    if other_b.ball_type == "solid" or other_b.ball_type == "red":
                        dist = np.sqrt((cb.x - other_b.x)**2 + (cb.y - other_b.y)**2)
                        if dist < cb.radius * 2.5:  # 距离很近 → 可能是同一花球的两面
                            nearby_solid = True
                            break
                
                if nearby_solid and self._locked_cue_position is not None and self._cue_lock_frames >= 2:
                    # 远离锁定位置且有附近全色球 → 花球白色面
                    _mark_as_stripe(cb, preserve_color=True)
                    _update_lock(cb, increment=False)
                else:
                    # 母球确认
                    cb.confidence = min(0.95, cue_score + 0.15)
                    _update_lock(cb, increment=True)
            elif cue_score >= 0.35:
                # 边界情况：可能是母球但不够确信
                # 如果有跨帧锁定且位置接近，保留
                if self._locked_cue_position is not None and self._cue_lock_frames >= 3:
                    lx, ly = self._locked_cue_position
                    dist_to_lock = np.sqrt((cb.x - lx)**2 + (cb.y - ly)**2)
                    max_move = self._locked_cue_radius * 2 if self._locked_cue_radius else 40
                    if dist_to_lock < max_move:
                        cb.confidence = 0.65
                        _update_lock(cb, increment=True)
                    else:
                        _mark_as_stripe(cb)
                        _update_lock(cb, increment=False)
                else:
                    _mark_as_stripe(cb, preserve_color=True)
                    _update_lock(cb, increment=False)
            else:
                # 评分太低 → 不是母球
                _mark_as_stripe(cb, preserve_color=True)
                _update_lock(cb, increment=False)
            return balls
        
        # 多个母球候选 → 评分最高的是真母球
        scored_candidates = []
        for i, b in cue_balls:
            s = _compute_cue_score_for_ball(b)
            scored_candidates.append((i, b, s))
        
        # 按评分降序排列
        scored_candidates.sort(key=lambda x: x[2], reverse=True)
        best_idx, best_b, best_score = scored_candidates[0]
        
        # 如果最高分都太低，用跨帧锁定救场
        if best_score < 0.45 and self._locked_cue_position is not None and self._cue_lock_frames > 0:
            lx, ly = self._locked_cue_position
            nearest_idx, nearest_b, nearest_dist = None, None, float("inf")
            for i, b, s in scored_candidates:
                dist = np.sqrt((b.x - lx)**2 + (b.y - ly)**2)
                if dist < nearest_dist:
                    nearest_dist = dist
                    nearest_idx = i
                    nearest_b = b
            max_move = self._locked_cue_radius * 3 if self._locked_cue_radius else 50
            if nearest_dist < max_move and nearest_b is not None:
                best_idx, best_b = nearest_idx, nearest_b
        
        # 标记真母球，其余修正为 stripe
        for i, b, s in scored_candidates:
            if i == best_idx:
                b.confidence = min(0.95, max(0.60, best_score + 0.15))
                _update_lock(b, increment=True)
            else:
                real_type = self._detect_true_color_from_ring(frame, int(b.x), int(b.y), int(b.radius))
                if real_type is None or real_type == "cue":
                    real_type = "stripe"
                b.ball_type = real_type
                # ★ 保留具体颜色信息，stripe类型时恢复原始颜色名
                if real_type == "stripe":
                    _mark_as_stripe(b, preserve_color=True)
                else:
                    b.color_name = self._type_to_name(real_type)
                    b.color_hex = self._type_to_hex(real_type)
        
        return balls

    def _detect_true_color_from_ring(self, frame: np.ndarray, cx: int, cy: int, radius: int) -> Optional[str]:
        """
        从球的环形边缘区域检测真实颜色。
        特别优化花色球：花色球的边缘环形区域混合了白色和彩色，
        需要排除白色像素，只从彩色像素中提取色相。
        
        返回 ball_type（如 "solid", "red", "black"），若无法确定则返回 None。
        """
        h, w = frame.shape[:2]
        r = max(radius, 5)
        y1, y2 = max(0, cy - r), min(h, cy + r)
        x1, x2 = max(0, cx - r), min(w, cx + r)
        if y2 <= y1 or x2 <= x1:
            return None

        roi = frame[y1:y2, x1:x2]
        roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        ball_h, ball_w = roi_hsv.shape[:2]
        ball_cx, ball_cy = ball_w // 2, ball_h // 2
        yy, xx = np.ogrid[:ball_h, :ball_w]
        dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)

        # 取外圈环形（半径 55%~100%）的像素
        edge_mask = (dist > r * 0.55) & (dist <= r)
        edge_pixels = roi_hsv[edge_mask]
        if len(edge_pixels) < 10:
            return None

        # --- 花色球优化：排除白色像素，只用彩色像素判断 ---
        # 花色球边缘环中白色和彩色混合，需要分离
        colored_edge = edge_pixels[edge_pixels[:, 1] > 50]
        
        # 如果彩色边缘像素足够，用彩色像素；否则用全部边缘像素
        if len(colored_edge) >= 8:
            use_pixels = colored_edge
        else:
            use_pixels = edge_pixels
        
        edge_h = np.median(use_pixels[:, 0])
        edge_s = np.median(use_pixels[:, 1])
        edge_v = np.median(use_pixels[:, 2])

        # 边缘有色素的比例（原始边缘，含白色）
        colored_ratio = np.mean(edge_pixels[:, 1] > 50)

        if colored_ratio < 0.08:
            return None  # 边缘几乎全白，可能是真母球

        # 按色相判断颜色类型
        # ★ 修复：红/橙细分，红球 H 缩小到 <=5，橙色扩展到 5-28
        if edge_h <= 5 or edge_h >= 168:
            if edge_s > 80:
                return "red"
            else:
                return "solid"
        elif 5 < edge_h <= 28:
            return "solid"  # 橙色（扩展 H 范围 5-28，覆盖偏红橙到偏黄橙）
        elif 150 <= edge_h <= 178:
            return "solid"  # 粉色
        elif 28 < edge_h <= 38:
            return "solid"  # 黄色
        elif 38 < edge_h <= 88:
            # 绿色需要额外验证：边缘饱和度必须明显高于典型桌布
            # 桌布绿色通常 S < 55，球绿色通常 S > 65
            if edge_s > 55:
                return "solid"  # 绿色（确认不是桌布）
            else:
                return None  # 饱和度太低 → 可能是桌布
        elif 88 < edge_h <= 132:
            return "solid"  # 蓝色
        elif 132 < edge_h <= 152:
            return "solid"  # 紫色
        else:
            return "solid" if edge_s > 35 else None

    @staticmethod
    def _type_to_name(ball_type: str) -> str:
        mapping = {"cue": "白球(母球)", "solid": "全色球", "stripe": "花色球",
                   "red": "红球", "black": "黑球", "color": "彩球", "pink": "粉球",
                   "unknown": "待识别"}
        return mapping.get(ball_type, "待识别")

    @staticmethod
    def _type_to_hex(ball_type: str) -> str:
        mapping = {"cue": "#FFFFFF", "solid": "#808080", "stripe": "#808080",
                   "red": "#D03030", "black": "#101010", "color": "#808080", "pink": "#E080B0"}
        return mapping.get(ball_type, "#888888")

    # ================================================================
    # 母球评分模型 —— 统一的母球识别逻辑
    # ================================================================
    def _score_cue_ball(self, roi_hsv: np.ndarray, roi_bgr: np.ndarray,
                        dist_from_center: np.ndarray, r: float,
                        has_red_dots: bool, is_stripe_ball: bool,
                        half_white_half_color: bool, half_white_half_color_strong: bool) -> float:
        """
        母球统一评分模型：返回 0.0 ~ 1.0 的母球置信度分数。
        
        评分策略（加权累加，正分=像母球，负分=不像母球）：
        
        正分特征（最高+0.80）：
        - 全局白色占比高（宽松白 S<80, V>130）
        - 中心区域纯白（V高+S低）
        - 检测到红点
        - 低饱和度（母球整体偏白）
        
        负分特征（最高-0.85）：
        - 半白半色特征（花色球白面朝上）
        - 边缘有色像素（花色球彩色面外露）
        - 严格有色占比高（球面有真正颜色）
        - 环形带特征（花色球特有）
        - 球面存在高浓度颜色局部区域
        
        阈值：
        - >= 0.65 → 母球
        - 0.45 ~ 0.65 → 可能是母球（需要额外验证）
        - < 0.45 → 不是母球
        """
        ball_h, ball_w = roi_hsv.shape[:2]
        if ball_h < 5 or ball_w < 5:
            return 0.0
        
        # --- 全局像素统计 ---
        all_mask = dist_from_center <= r
        all_pixels = roi_hsv[all_mask]
        if len(all_pixels) < 20:
            return 0.0
        
        # ★ 先分离"被绿光照亮"的假色像素（H 40-88, S 55-80）vs 真正有色
        greenlit_mask = (all_pixels[:, 0] > 40) & (all_pixels[:, 0] <= 88) & \
                        (all_pixels[:, 1] > 55) & (all_pixels[:, 1] <= 80)
        non_greenlit = ~greenlit_mask
        
        # 严格白: S<65, V>145
        strict_white = np.mean((all_pixels[:, 1] < 65) & (all_pixels[:, 2] > 145))
        # 宽松白: S<80, V>130（容忍绿桌布染色）
        loose_white = np.mean((all_pixels[:, 1] < 80) & (all_pixels[:, 2] > 130))
        # 超宽松白: S<100, V>105（极端暗光+绿光照亮——进一步放宽）
        very_loose_white = np.mean((all_pixels[:, 1] < 100) & (all_pixels[:, 2] > 105))
        
        # 有色像素：S>50（低阈值，任何有颜色痕迹）
        colored_s50 = np.mean(all_pixels[:, 1] > 50)
        # 严格有色：S>80，但排除绿光照亮假色（被绿桌布染色的白像素不应算作有色）
        colored_s80 = np.mean((all_pixels[:, 1] > 80) & non_greenlit)
        # 绿光照亮占比（辅助判断母球被绿光染色的程度，用于补偿评分）
        greenlit_ratio = np.mean(greenlit_mask)
        
        # 暗像素：V<75（母球在阴影中可能偏暗）
        dark_ratio = np.mean(all_pixels[:, 2] < 75)
        
        # 全局中位数
        median_s = np.median(all_pixels[:, 1])
        median_v = np.median(all_pixels[:, 2])
        
        # --- 中心区域统计 ---
        center_mask = dist_from_center <= r * 0.35
        center_pixels = roi_hsv[center_mask]
        if len(center_pixels) < 5:
            center_v = median_v
            center_s = median_s
        else:
            center_v = np.median(center_pixels[:, 2])
            center_s = np.median(center_pixels[:, 1])
        
        center_is_pure_white = center_v > 185 and center_s < 55
        center_is_white = center_v > 165 and center_s < 70
        center_is_loose_white = center_v > 145 and center_s < 90
        
        # --- 边缘区域统计 ---
        edge_mask = (dist_from_center > r * 0.70) & (dist_from_center <= r)
        edge_pixels = roi_hsv[edge_mask]
        if len(edge_pixels) > 10:
            # 真正有色（排除绿光照亮假色）
            edge_s_gt_55 = edge_pixels[:, 1] > 55
            edge_greenlit = (edge_pixels[:, 0] > 40) & (edge_pixels[:, 0] <= 88) & \
                           (edge_pixels[:, 1] > 55) & (edge_pixels[:, 1] <= 80)
            edge_colored = np.mean(edge_s_gt_55 & (~edge_greenlit))
        else:
            edge_colored = 0.0
        
        # --- 半色球核心特征检测：局部高浓度颜色区域 ---
        # 花色球白色面朝上时，球面上仍有彩色部分（在球的某侧）
        # 通过检测球面不同区域的颜色分布来发现这种不对称性
        local_color_concentration = 0.0
        if ball_h > 12 and ball_w > 12:
            # 分成 4 个象限
            hh, hw = ball_h // 2, ball_w // 2
            quadrants = [
                roi_hsv[:hh, :hw, :],    # 左上
                roi_hsv[:hh, hw:, :],    # 右上
                roi_hsv[hh:, :hw, :],    # 左下
                roi_hsv[hh:, hw:, :],    # 右下
            ]
            quad_color_ratios = []
            for q in quadrants:
                q_flat = q.reshape(-1, 3)
                if len(q_flat) > 10:
                    # 严格有色占比
                    q_colored = np.mean(q_flat[:, 1] > 80)
                    quad_color_ratios.append(q_colored)
            if len(quad_color_ratios) >= 4:
                max_q = max(quad_color_ratios)
                min_q = min(quad_color_ratios)
                # 某个象限颜色浓度远高于其他 → 局部颜色区域
                if max_q > 0.20 and max_q > min_q * 3.0:
                    local_color_concentration = max_q
        
        # --- 正分计算 ---
        score = 0.0
        
        # 1. 宽松白占比（核心指标，权重最高）
        if loose_white > 0.85:
            score += 0.30
        elif loose_white > 0.75:
            score += 0.24
        elif loose_white > 0.65:
            score += 0.18
        elif loose_white > 0.55:
            score += 0.10
        
        # 1b. 超宽松白（极端暗光+绿光场景下的补偿——阈值放宽到S<100,V>105）
        if loose_white < 0.55 and very_loose_white > 0.60:
            score += 0.12
        elif very_loose_white > 0.70:
            score += 0.08
        
        # 1c. 绿光补偿：母球被绿桌布照亮后 loose_white 下降，但 greenlit_ratio 高
        # 如果绿光照亮占比高(>25%)且真有色占比低，说明白色只是被染绿了
        if greenlit_ratio > 0.25 and colored_s80 < 0.10 and loose_white < 0.55:
            score += 0.10
        
        # 2. 严格白占比（更可靠的白色特征）
        if strict_white > 0.75:
            score += 0.15
        elif strict_white > 0.60:
            score += 0.10
        
        # 3. 中心白色（母球中心一定是最白的）
        if center_is_pure_white:
            score += 0.12
        elif center_is_white:
            score += 0.08
        elif center_is_loose_white:
            score += 0.04
        
        # 4. 红点检测（母球最强特征）
        if has_red_dots:
            score += 0.20
        
        # 5. 低饱和度（母球整体偏白，S低）
        if median_s < 35:
            score += 0.08
        elif median_s < 50:
            score += 0.04
        
        # --- 负分计算 ---
        
        # 6. 半白半色强证据（花色球白面朝上，最关键的排除特征）
        if half_white_half_color_strong:
            score -= 0.40
        elif half_white_half_color:
            score -= 0.25
        
        # 7. 严格有色占比高（球面有真正的颜色，不是母球）
        # ★ colored_s80 已排除绿光照亮假色，真正代表球面颜色
        if colored_s80 > 0.30:
            score -= 0.30
        elif colored_s80 > 0.20:
            score -= 0.20
        elif colored_s80 > 0.12:
            score -= 0.12
        
        # 8. 边缘有色（花色球彩色面外露）
        if edge_colored > 0.15:
            score -= 0.15
        elif edge_colored > 0.10:
            score -= 0.08
        
        # 9. 花色球环形带特征
        if is_stripe_ball:
            score -= 0.25
        
        # 10. 局部高浓度颜色区域（半色球核心特征）
        if local_color_concentration > 0.25:
            score -= 0.20
        elif local_color_concentration > 0.15:
            score -= 0.10
        
        # 11. 有色像素（S>50）占比过高（即使不是S>80的严格有色，也有颜色痕迹）
        # ★ 但如果大部分有色是绿光照亮，不应惩罚
        # 使用排除绿光假色后的真有色占比
        true_colored_s50 = np.mean((all_pixels[:, 1] > 50) & non_greenlit)
        if true_colored_s50 > 0.45:
            score -= 0.15
        elif true_colored_s50 > 0.35:
            score -= 0.08
        
        # 12. 整体偏暗且白占比不够（可能是暗光下的全色球）
        if dark_ratio > 0.55 and loose_white < 0.40:
            score -= 0.10
        
        # --- 收尾：限制分数范围 ---
        score = max(0.0, min(1.0, score))
        
        # ★ 硬性排除规则（无论分数多少）：
        # - 半白半色强证据 → 绝不可能是母球
        # - 严格有色 > 30% → 绝不可能是母球
        if half_white_half_color_strong:
            return 0.0
        if colored_s80 > 0.35:
            return 0.0
        if is_stripe_ball and not has_red_dots:
            # 有环形带但没有红点 → 花色球
            return min(score, 0.30)
        
        return score

    def _has_cue_red_dots(self, frame: np.ndarray, cx: int, cy: int, radius: int,
                           roi_hsv: np.ndarray = None, dist_from_center: np.ndarray = None) -> bool:
        """
        检测球的圆形区域内是否存在母球特有的红色标记点。
        母球（中式八球/斯诺克白球）表面通常有红色圆点标记，
        无论是在滚动还是静止状态下都可见。
        
        返回 True 表示检测到红色标记点，极大概率为母球。
        
        roi_hsv, dist_from_center: 可选，如果调用方已预计算，传入可避免重复计算
        """
        if roi_hsv is None:
            h, w = frame.shape[:2]
            r = max(radius, 5)
            y1, y2 = max(0, cy - r), min(h, cy + r)
            x1, x2 = max(0, cx - r), min(w, cx + r)
            if y2 <= y1 or x2 <= x1:
                return False
            roi = frame[y1:y2, x1:x2]
            if roi.size == 0:
                return False
            roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        else:
            r = max(radius, 5)

        ball_h, ball_w = roi_hsv.shape[:2]
        if dist_from_center is None:
            ball_cx, ball_cy = ball_w // 2, ball_h // 2
            yy, xx = np.ogrid[:ball_h, :ball_w]
            dist_from_center = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)

        # 只在球的内部区域（半径 85% 内）检测红点，排除边缘干扰
        inner_mask = dist_from_center <= r * 0.85
        inner_pixels = roi_hsv[inner_mask]

        if len(inner_pixels) < 20:
            return False

        # 红点检测条件：
        # - H 在红色范围（0-15 或 160-180），放宽色相范围覆盖偏橙红光
        # - S 饱和度中等以上（★ >35，从50降低，反光/阴影会导致饱和度下降）
        # - V 亮度适中（★ >35，从50降低，暗光下红点亮度会下降）
        red_h_mask = ((inner_pixels[:, 0] <= 15) | (inner_pixels[:, 0] >= 160))
        red_s_mask = inner_pixels[:, 1] > 35
        red_v_mask = inner_pixels[:, 2] > 35
        red_pixel_mask = red_h_mask & red_s_mask & red_v_mask

        red_pixel_count = np.sum(red_pixel_mask)
        total_inner_pixels = len(inner_pixels)
        red_ratio = red_pixel_count / total_inner_pixels

        # 母球红点通常占球面面积很小（0.3%~10%），不会是大片红色
        # 太小可能是噪声，太大可能是红球而非母球
        # 对小球（radius < 18）适当放宽下限
        red_ratio_lower = 0.002 if radius < 18 else 0.003
        red_ratio_upper = 0.12  # 上限放宽，大球可能有多个红点

        if red_ratio_lower <= red_ratio <= red_ratio_upper:
            # 进一步验证：红点应该是聚集的小斑点
            # ★ 对小球降低最低像素数要求（从4降到3）
            min_red_pixels = 3 if radius < 18 else 5
            if red_pixel_count >= min_red_pixels:
                return True

        # ★ 补充1：宽松红点——H在红色范围但S/V略低于阈值（反光极端情况）
        # S>25, V>25，且像素数>=8
        loose_red_mask = red_h_mask & (inner_pixels[:, 1] > 25) & (inner_pixels[:, 2] > 25)
        loose_red_count = np.sum(loose_red_mask)
        loose_red_ratio = loose_red_count / total_inner_pixels
        if loose_red_count >= 8 and 0.0015 <= loose_red_ratio <= 0.15:
            return True

        # 补充2：如果红色像素数量特别多（>=15）但比例偏小（因球大），也认为有红点
        # 这处理了大白球上红点比例恰好低于下限但像素数足够的情况
        if red_pixel_count >= 15 and red_ratio >= 0.0015:
            return True

        return False

    def _has_white_band(self, frame: np.ndarray, cx: int, cy: int, radius: int,
                         colored_ratio_threshold: float = 0.12,
                         roi_hsv: np.ndarray = None, dist: np.ndarray = None) -> Tuple[bool, float, bool, bool]:
        """
        检测球的边缘区域是否存在白色环形带（花色球的核心特征）。
        
        花色球结构：上下是两个白色半球，中间是一条彩色环带。
        因此从任意角度看，球的边缘区域都会有白色像素。
        
        全色球结构：整个球是同一种颜色，边缘没有白色带。
        
        检测策略（增强版）：
        - 采样球的多个环形层（从外到内）
        - 如果外圈白色占比显著高于内圈，则为花色球
        - 新增：白色扇形检测（花色球白色面朝上时，白色集中在半圆区域）
        - 新增：全局白-色混合度检测（即使没有清晰环形带，只要球面上白色和颜色混合，也是花色球）
        
        Returns:
            (is_stripe, stripe_confidence, half_white_half_color, half_white_half_color_strong)
            stripe_confidence: 0~1，越高越像花色球
            half_white_half_color: 半白半色特征（水平或垂直方向）
            half_white_half_color_strong: 强半白半色证据
            ！！！同时通过 _stripe_color_info 传出边缘颜色信息，供后续颜色识别使用！！！
        
        roi_hsv, dist: 可选，如果调用方已预计算，传入可避免重复计算
        """
        r = max(radius, 5)
        if roi_hsv is None:
            h, w = frame.shape[:2]
            y1, y2 = max(0, cy - r), min(h, cy + r)
            x1, x2 = max(0, cx - r), min(w, cx + r)
            if y2 <= y1 or x2 <= x1:
                return False, 0.0, False, False
            roi = frame[y1:y2, x1:x2]
            roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        else:
            # roi_hsv 已传入，但 roi (BGR) 也需要用于全色球保护的 BGR 通道分析
            # 从 frame 中重新提取对应的 BGR ROI
            h, w = frame.shape[:2]
            y1, y2 = max(0, cy - r), min(h, cy + r)
            x1, x2 = max(0, cx - r), min(w, cx + r)
            if y2 <= y1 or x2 <= x1:
                return False, 0.0, False, False
            roi = frame[y1:y2, x1:x2]

        ball_h, ball_w = roi_hsv.shape[:2]
        ball_cx, ball_cy = ball_w // 2, ball_h // 2
        if dist is None:
            yy, xx = np.ogrid[:ball_h, :ball_w]
            dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)

        # 白色判定条件：低饱和度 + 高亮度（母球/白色区域特征）
        def white_mask(pixels):
            if len(pixels) < 5:
                return 0.0
            return np.mean((pixels[:, 1] < 60) & (pixels[:, 2] > 170))

        # ★ 宽松白色：半色球白色面被绿光照亮后 S 升高 V 降低，需要更宽松的白色定义
        def loose_white_mask(pixels):
            if len(pixels) < 5:
                return 0.0
            return np.mean((pixels[:, 1] < 80) & (pixels[:, 2] > 130))

        # 有颜色判定：饱和度高
        def colored_mask(pixels):
            if len(pixels) < 5:
                return 0.0
            # ★ 修复：排除被绿光照亮的假色像素（H40-88, S55-80）
            # 这些像素是白色面被绿色桌布照亮后的特征，不是真正的有色像素
            s_gt_55 = pixels[:, 1] > 55
            greenlit_white = (pixels[:, 0] > 40) & (pixels[:, 0] <= 88) & \
                            (pixels[:, 1] > 55) & (pixels[:, 1] <= 80)
            true_colored = s_gt_55 & (~greenlit_white)
            return np.mean(true_colored)

        # 外圈环形（半径 72%-100%）：花色球此处白色明显
        outer_mask = (dist > r * 0.72) & (dist <= r)
        outer_pixels = roi_hsv[outer_mask]
        outer_white_ratio = white_mask(outer_pixels)

        # 中圈环形（半径 50%-72%）：花色球此处可能有颜色过渡
        mid_mask = (dist > r * 0.50) & (dist <= r * 0.72)
        mid_pixels = roi_hsv[mid_mask]
        mid_white_ratio = white_mask(mid_pixels)

        # 内圈（半径 0-50%）：全色球此处颜色饱和
        inner_mask = dist <= r * 0.50
        inner_pixels = roi_hsv[inner_mask]
        inner_white_ratio = white_mask(inner_pixels)

        # 有颜色像素比例（中心区域）
        inner_colored = np.mean(inner_pixels[:, 1] > 60) if len(inner_pixels) > 5 else 0

        # --- 新增：全局白-色混合度分析 ---
        # 整个球区域的白像素和彩色像素占比
        all_mask = dist <= r
        all_pixels = roi_hsv[all_mask]
        global_white_ratio = white_mask(all_pixels) if len(all_pixels) > 10 else 0
        global_colored_ratio = colored_mask(all_pixels) if len(all_pixels) > 10 else 0
        
        # 白-色混合度：球面上既有白色又有颜色 → 花色球
        mix_score = 0.0
        if global_white_ratio > 0.20 and global_colored_ratio > 0.15:
            # 两者都显著 → 非常像花色球
            mix_score = min(0.4, (global_white_ratio + global_colored_ratio) * 0.5)
        elif global_white_ratio > 0.25 and global_colored_ratio > 0.08:
            mix_score = min(0.25, (global_white_ratio + global_colored_ratio) * 0.35)

        # --- 新增：白色扇形检测（花色球白色面朝上时，白色集中在球的一侧）---
        # 将球分成左右和上下两半，如果一半白一半有色 → 花色球
        half_white_half_color = False
        half_white_half_color_strong = False  # 更强的半白半色证据
        if ball_h > 10 and ball_w > 10:
            half_w = ball_w // 2
            half_h = ball_h // 2
            left_half = roi_hsv[:, :half_w, :]
            right_half = roi_hsv[:, half_w:, :]
            top_half = roi_hsv[:half_h, :, :]
            bottom_half = roi_hsv[half_h:, :, :]
            # 构建掩码
            yy2, xx2 = np.ogrid[:ball_h, :ball_w]
            full_dist = np.sqrt((xx2 - ball_cx)**2 + (yy2 - ball_cy)**2)
            
            # 左/右半
            left_dist = full_dist[:, :half_w]
            right_dist = full_dist[:, half_w:]
            left_in_ball = (left_dist <= r)
            right_in_ball = (right_dist <= r)
            
            left_white = 0.0; left_colored = 0.0
            right_white = 0.0; right_colored = 0.0
            if left_in_ball.any():
                left_px = roi_hsv[:, :half_w, :][left_in_ball]
                left_white = white_mask(left_px)
                left_colored = colored_mask(left_px)
            if right_in_ball.any():
                right_px = roi_hsv[:, half_w:, :][right_in_ball]
                right_white = white_mask(right_px)
                right_colored = colored_mask(right_px)
            
            # 上/下半（捕获垂直方向的半白半色，如白面朝上+绿色在下）
            top_dist = full_dist[:half_h, :]
            bottom_dist = full_dist[half_h:, :]
            top_in_ball = (top_dist <= r)
            bottom_in_ball = (bottom_dist <= r)
            
            top_white = 0.0; top_colored = 0.0
            bottom_white = 0.0; bottom_colored = 0.0
            if top_in_ball.any():
                top_px = roi_hsv[:half_h, :, :][top_in_ball]
                top_white = white_mask(top_px)
                top_colored = colored_mask(top_px)
            if bottom_in_ball.any():
                bottom_px = roi_hsv[half_h:, :, :][bottom_in_ball]
                bottom_white = white_mask(bottom_px)
                bottom_colored = colored_mask(bottom_px)
            
            # 半白半色特征：一侧白一侧有色（水平方向）
            hw_check = ((left_white > 0.25 and right_colored > 0.15) or
                       (right_white > 0.25 and left_colored > 0.15) or
                       (left_colored > 0.25 and right_white > 0.15) or
                       (right_colored > 0.25 and left_white > 0.15))
            # 半白半色特征：一侧白一侧有色（垂直方向）
            vw_check = ((top_white > 0.25 and bottom_colored > 0.15) or
                       (bottom_white > 0.25 and top_colored > 0.15) or
                       (top_colored > 0.25 and bottom_white > 0.15) or
                       (bottom_colored > 0.25 and top_white > 0.15))
            
            half_white_half_color = hw_check or vw_check
            # 强证据：两个方向都检测到，或单方向非常明显
            half_white_half_color_strong = (hw_check and vw_check) or \
                (hw_check and max(left_white, right_white) > 0.40 and max(left_colored, right_colored) > 0.25) or \
                (vw_check and max(top_white, bottom_white) > 0.40 and max(top_colored, bottom_colored) > 0.25)
            
            # ★★★ 宽松白回退检测 ★★★
            # 半色球白色面被绿色桌布照亮后，严格白(S<60,V>170)识别率下降
            # 需要用宽松白(S<80,V>130)重新检测半白半色特征
            if not half_white_half_color and ball_h > 10 and ball_w > 10:
                # 用宽松白重新计算各半的白像素占比
                lw_left = loose_white_mask(left_px) if left_in_ball.any() else 0
                lw_right = loose_white_mask(right_px) if right_in_ball.any() else 0
                lw_top = loose_white_mask(top_px) if top_in_ball.any() else 0
                lw_bottom = loose_white_mask(bottom_px) if bottom_in_ball.any() else 0
                
                # 宽松白+有色混合检测（半色球白色面被照亮后仍应有白-色分离）
                lhw_check = ((lw_left > 0.25 and right_colored > 0.15) or
                           (lw_right > 0.25 and left_colored > 0.15) or
                           (left_colored > 0.25 and lw_right > 0.15) or
                           (right_colored > 0.25 and lw_left > 0.15))
                lvw_check = ((lw_top > 0.25 and bottom_colored > 0.15) or
                           (lw_bottom > 0.25 and top_colored > 0.15) or
                           (top_colored > 0.25 and lw_bottom > 0.15) or
                           (bottom_colored > 0.25 and lw_top > 0.15))
                
                if lhw_check or lvw_check:
                    half_white_half_color = True
                    # 宽松白检测到的半白半色 → 不设strong，避免误触发过强逻辑
                    # half_white_half_color_strong 保持原值

        # --- 花色球判定逻辑 ---
        # 条件1：外圈白色占比明显高于中圈（白色环形带特征）
        outer_white_drop = outer_white_ratio - mid_white_ratio

        # 条件2：中心区域有颜色（不是全白球）
        center_has_color = inner_colored > colored_ratio_threshold

        # 条件3：外圈白色占比足够高
        outer_has_white = outer_white_ratio > 0.12  # 从0.15放宽到0.12

        # 条件4：从外到内白色递减（环形带特征）
        white_gradient = outer_white_ratio > mid_white_ratio > inner_white_ratio

        # 综合评分
        stripe_score = 0.0
        if center_has_color:
            stripe_score += 0.20
        if outer_has_white:
            stripe_score += 0.18
        if outer_white_drop > 0.06:  # 从0.08放宽到0.06
            stripe_score += 0.22
        if white_gradient:
            stripe_score += 0.12
        # 外圈白色越强，越像花色球
        stripe_score += min(0.15, outer_white_ratio * 0.3)
        # 白-色混合度加分
        stripe_score += mix_score
        # 半白半色加分
        if half_white_half_color:
            stripe_score += 0.20
        if half_white_half_color_strong:
            stripe_score += 0.15

        # ★★★ 全色球保护：高饱和度纯色球不应被误判为花色球 ★★★
        # 全色球在强光下会产生高光（被误判为白色）和阴影（本色），
        # 导致 half_white_half_color 误触发。通过全局饱和度检测排除。
        # 真正的花色球：白色面饱和度低(S<60)，彩色面饱和度高(S>80)，
        # 全局饱和度中位数不会特别高。
        # 全色球：全局饱和度中位数高（>70），且严格有色像素占比高（>40%）。
        solid_guard = False
        if len(all_pixels) > 20:
            all_s_median = np.median(all_pixels[:, 1])
            all_v_median = np.median(all_pixels[:, 2])
            # 严格有色：S>80（真正的彩色像素，不是被照亮的白色）
            strict_colored_ratio = np.mean(all_pixels[:, 1] > 80)
            # 全色球特征：全局饱和度高 + 严格有色占比高 + 亮度不低（排除黑球）
            if all_s_median > 70 and strict_colored_ratio > 0.40 and all_v_median > 80:
                solid_guard = True
            # 额外：BGR 单一通道优势检测（全蓝球B高，全粉球R高）
            # 如果某个颜色通道显著高于其他两个，说明是纯色球而非白-色混合
            roi_bgr_guard = roi[all_mask]
            if len(roi_bgr_guard) > 15:
                bg_b = np.median(roi_bgr_guard[:, 0])
                bg_g = np.median(roi_bgr_guard[:, 1])
                bg_r = np.median(roi_bgr_guard[:, 2])
                bg_max = max(bg_b, bg_g, bg_r)
                bg_min = min(bg_b, bg_g, bg_r)
                bg_mid = bg_b + bg_g + bg_r - bg_max - bg_min
                # 单一通道显著优势：最大值比次大值高15%以上，且比最小值高30%以上
                if bg_max > 0 and (bg_max - bg_mid) / bg_max > 0.15 and (bg_max - bg_min) / bg_max > 0.30:
                    # 同时该颜色通道对应的HSV色相一致（排除白球BGR均衡的情况）
                    if all_s_median > 55 and strict_colored_ratio > 0.25:
                        solid_guard = True
        
        if solid_guard:
            # 全色球保护：大幅降低 stripe_score，阻止 half_white_half_color 触发
            stripe_score *= 0.30  # 分数降到原来的30%
            # 如果 stripe_score 仍 >= 0.40，强制降到 0.35 以下
            if stripe_score >= 0.35:
                stripe_score = 0.34
            # 强制关闭 half_white_half_color（避免后续回退路径误用）
            half_white_half_color = False
            half_white_half_color_strong = False

        # 花色球判定：stripe_score >= 0.40 且中心有颜色
        # 但如果半白半色特征非常强，即使中心偏白也判定为花色球
        # （花色球白色面朝上时，中心就是白的）
        is_stripe = (stripe_score >= 0.40 and center_has_color)
        if not is_stripe and half_white_half_color and mix_score > 0.10:
            is_stripe = True
            stripe_score = max(stripe_score, 0.40)
        if not is_stripe and half_white_half_color_strong:
            # 强半白半色证据 → 几乎肯定是花色球，即使中心白、混合度低
            is_stripe = True
            stripe_score = max(stripe_score, 0.45)
        # 额外：如果水平+垂直都是半白半色，stripe_score >= 0.35 就判定
        if not is_stripe and half_white_half_color_strong and stripe_score >= 0.35:
            is_stripe = True
            stripe_score = max(stripe_score, 0.35)
        # ★ 新增：半色球白色面朝上时，中心可能没有颜色（center_has_color=False）
        # 但半白半色特征 + 外圈有白色 + 全局混合度足够 → 也是花色球
        if not is_stripe and half_white_half_color and outer_white_ratio > 0.08 and mix_score > 0.08:
            is_stripe = True
            stripe_score = max(stripe_score, 0.38)
        # ★ 新增：非常强的半白半色证据（水平+垂直），即使其他条件不满足
        if not is_stripe and half_white_half_color and (hw_check or vw_check) and global_white_ratio > 0.15 and global_colored_ratio > 0.05:
            is_stripe = True
            stripe_score = max(stripe_score, 0.35)

        return is_stripe, stripe_score, half_white_half_color, half_white_half_color_strong

    # ================================================================
    # 多尺度自适应检测 —— 解决暗光/小目标漏检问题
    # ================================================================
    def _multi_scale_detect(self, frame: np.ndarray, table_info: TableInfo,
                            hsv: np.ndarray, table_mask: np.ndarray,
                            color_ranges: list, min_area: int, min_r: int, max_r: int
                            ) -> List[Tuple[float, float, float, str, str, str]]:
        """
        多尺度检测：在不同分辨率和参数组合下重复检测，合并结果。
        解决暗光条件下单次检测漏球过多的问题。
        
        策略：
        1. 原始尺度：标准参数（当前配置）
        2. 增强对比度：CLAHE+3.0 clipLimit（放大暗光区域细节）
        3. 放宽HoughCircles：param2=10（极低阈值，捕获微弱圆信号）
        """
        all_candidates = []  # [(cx, cy, radius, color_name, color_hex, ball_type), ...]
        all_positions = set()
        
        scales_to_try = [1.0]
        if max(frame.shape[:2]) > 720:
            scales_to_try.append(0.75)  # 中等缩放
        
        for scale in scales_to_try:
            if scale < 1.0:
                new_w = int(frame.shape[1] * scale)
                new_h = int(frame.shape[0] * scale)
                work_frame = cv2.resize(frame, (new_w, new_h))
                work_hsv = cv2.cvtColor(work_frame, cv2.COLOR_BGR2HSV)
                work_mask = cv2.resize(table_mask, (new_w, new_h)) if table_mask is not None else None
                s_min_r = max(4, int(min_r * scale))
                s_max_r = int(max_r * scale)
                s_min_area = max(15, int(min_area * scale * scale))
            else:
                work_frame = frame
                work_hsv = hsv
                work_mask = table_mask
                s_min_r, s_max_r, s_min_area = min_r, max_r, min_area
            
            # 遍历颜色范围
            for lower, upper, color_name, color_hex, ball_type in color_ranges:
                adj_lower, adj_upper = self._get_adjusted_range(lower, upper)
                color_mask = cv2.inRange(work_hsv, adj_lower, adj_upper)
                if work_mask is not None:
                    color_mask = cv2.bitwise_and(color_mask, color_mask, mask=work_mask)
                
                kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
                color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_OPEN, kernel, iterations=1)
                color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_CLOSE, kernel, iterations=1)
                
                contours, _ = cv2.findContours(color_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                for cnt in contours:
                    area = cv2.contourArea(cnt)
                    if area < s_min_area:
                        continue
                    (x, y), radius = cv2.minEnclosingCircle(cnt)
                    radius = int(radius)
                    if radius < s_min_r or radius > s_max_r:
                        continue
                    perimeter = cv2.arcLength(cnt, True) + 1e-6
                    circularity = 4 * np.pi * area / (perimeter * perimeter)
                    if circularity < 0.50:
                        continue
                    # 宽高比
                    rect = cv2.minAreaRect(cnt)
                    w_rect, h_rect = rect[1]
                    if min(w_rect, h_rect) < 1:
                        continue
                    if max(w_rect, h_rect) / min(w_rect, h_rect) > 2.5:
                        continue
                    
                    # 还原坐标
                    orig_x = x / scale
                    orig_y = y / scale
                    orig_r = radius / scale
                    
                    # 去重
                    pos_key = (int(orig_x) // 4, int(orig_y) // 4)
                    if pos_key in all_positions:
                        continue
                    all_positions.add(pos_key)
                    all_candidates.append((orig_x, orig_y, orig_r, color_name, color_hex, ball_type))
        
        # 去重后返回
        return self._deduplicate_candidates(all_candidates)
    
    def _deduplicate_candidates(self, candidates: List[Tuple[float, float, float, str, str, str]]
                                ) -> List[Tuple[float, float, float, str, str, str]]:
        """合并去重候选球，保留置信度更高的"""
        if len(candidates) <= 1:
            return candidates
        
        candidates_sorted = sorted(candidates, key=lambda x: x[2], reverse=True)
        used = set()
        result = []
        
        for cx, cy, cr, cn, ch, bt in candidates_sorted:
            dup = False
            for rx, ry, rr in [(r[0], r[1], r[2]) for r in result]:
                if np.sqrt((cx - rx)**2 + (cy - ry)**2) < min(cr, rr) * 0.7:
                    dup = True
                    break
            if not dup:
                result.append((cx, cy, cr, cn, ch, bt))
        
        return result

    def _quick_loose_half_check(self, roi_hsv: np.ndarray, all_pixels: np.ndarray,
                                  all_mask: np.ndarray, dist_from_center: np.ndarray,
                                  r: float, ball_cx: float, ball_cy: float) -> bool:
        """
        快速宽松白半白半色检测。
        
        半色球白色面被绿色桌布照亮后，严格白(S<60,V>170)识别率下降，
        导致 _has_white_band 返回 half_white_half_color=False。
        此方法使用宽松白(S<80,V>130)重新检测球面是否存在半白半色特征。
        
        Returns:
            True 如果检测到半白半色特征（应跳过绿球判定）
        """
        ball_h, ball_w = roi_hsv.shape[:2]
        if ball_h < 10 or ball_w < 10:
            return False
        
        half_w = ball_w // 2
        half_h = ball_h // 2
        
        yy2, xx2 = np.ogrid[:ball_h, :ball_w]
        full_dist = np.sqrt((xx2 - ball_cx)**2 + (yy2 - ball_cy)**2)
        
        # 左半区域
        left_ball_mask = (full_dist[:, :half_w] <= r)
        right_ball_mask = (full_dist[:, half_w:] <= r)
        top_ball_mask = (full_dist[:half_h, :] <= r)
        bottom_ball_mask = (full_dist[half_h:, :] <= r)
        
        lw_left = lw_right = lw_top = lw_bottom = 0.0
        col_left = col_right = col_top = col_bottom = 0.0
        
        # ★ 与 _has_white_band 的 colored_mask() 对齐：排除 H40-88,S55-80 的绿光照亮假色
        def true_colored_ratio(px):
            if len(px) < 5:
                return 0.0
            s_gt_55 = px[:, 1] > 55
            greenlit = (px[:, 0] > 40) & (px[:, 0] <= 88) & (px[:, 1] > 55) & (px[:, 1] <= 80)
            return np.mean(s_gt_55 & (~greenlit))
        
        if left_ball_mask.any():
            left_px = roi_hsv[:, :half_w, :][left_ball_mask]
            if len(left_px) > 5:
                lw_left = np.mean((left_px[:, 1] < 80) & (left_px[:, 2] > 130))
                col_left = true_colored_ratio(left_px)
        if right_ball_mask.any():
            right_px = roi_hsv[:, half_w:, :][right_ball_mask]
            if len(right_px) > 5:
                lw_right = np.mean((right_px[:, 1] < 80) & (right_px[:, 2] > 130))
                col_right = true_colored_ratio(right_px)
        if top_ball_mask.any():
            top_px = roi_hsv[:half_h, :, :][top_ball_mask]
            if len(top_px) > 5:
                lw_top = np.mean((top_px[:, 1] < 80) & (top_px[:, 2] > 130))
                col_top = true_colored_ratio(top_px)
        if bottom_ball_mask.any():
            bottom_px = roi_hsv[half_h:, :, :][bottom_ball_mask]
            if len(bottom_px) > 5:
                lw_bottom = np.mean((bottom_px[:, 1] < 80) & (bottom_px[:, 2] > 130))
                col_bottom = true_colored_ratio(bottom_px)
        
        # 半白半色特征：一侧宽松白>0.25，另一侧有色>0.15
        h_check = ((lw_left > 0.25 and col_right > 0.15) or
                   (lw_right > 0.25 and col_left > 0.15) or
                   (col_left > 0.25 and lw_right > 0.15) or
                   (col_right > 0.25 and lw_left > 0.15))
        v_check = ((lw_top > 0.25 and col_bottom > 0.15) or
                   (lw_bottom > 0.25 and col_top > 0.15) or
                   (col_top > 0.25 and lw_bottom > 0.15) or
                   (col_bottom > 0.25 and lw_top > 0.15))
        
        # 全局验证：如果整个球都是"被绿光照亮"的，则不是半白半色
        global_loose_white = np.mean((all_pixels[:, 1] < 80) & (all_pixels[:, 2] > 130))
        # ★ 排除绿光照亮假色后的真正有色占比
        all_s_gt_55 = all_pixels[:, 1] > 55
        all_greenlit = (all_pixels[:, 0] > 40) & (all_pixels[:, 0] <= 88) & \
                       (all_pixels[:, 1] > 55) & (all_pixels[:, 1] <= 80)
        global_true_colored = np.mean(all_s_gt_55 & (~all_greenlit))
        
        # 全局白占比太高（>80%）→ 可能是母球，不是半色球
        # 全局有色占比太高（>75%）→ 可能是全色球，不是半色球
        if global_loose_white > 0.80 or global_true_colored > 0.75:
            return False
        
        return h_check or v_check

    @staticmethod
    def _fast_classify(roi_hsv, dist, r, center_h, center_s, center_v, center_r, center_g, center_b):
        """YOLO球快速颜色分类：检测花球特征后，按全色/花色分别判定"""
        import numpy as np

        # 先检测是否是花球（半色球）：白色+有色混合
        is_stripe = False
        if roi_hsv is not None and roi_hsv.size > 0 and dist is not None:
            # 宽松白色：S<75, V>130（覆盖被绿光照亮的白色面）
            white_mask = (roi_hsv[:, :, 1] < 75) & (roi_hsv[:, :, 2] > 130)
            # 真正有色：S>50，排除绿光照亮假色
            greenlit = (roi_hsv[:, :, 0] > 35) & (roi_hsv[:, :, 0] <= 92) & \
                       (roi_hsv[:, :, 1] > 50) & (roi_hsv[:, :, 1] <= 85)
            colored_mask = (roi_hsv[:, :, 1] > 50) & (~greenlit)
            white_ratio = np.mean(white_mask)
            colored_ratio = np.mean(colored_mask)
            # 半色球特征：白色和有色都显著存在
            is_stripe = 0.12 < white_ratio < 0.80 and 0.12 < colored_ratio < 0.80

        # 白球（高置信度）
        if center_v > 200 and center_s < 40:
            return "白球(母球)", "cue", 0.70
        # 黑八
        if center_v < 50:
            return "黑八", "black", 0.80

        # 如果是花球，走花色判定分支
        if is_stripe:
            # 绿球
            if center_g > center_r * 1.04 and center_g > center_b * 1.04:
                return "半绿", "stripe", 0.55
            # 蓝球
            if center_b > center_r * 1.04 and center_b > center_g * 1.04:
                return "半蓝", "stripe", 0.55
            # 红球
            if center_r > center_g * 1.25 and center_r > center_b * 1.15:
                return "半红", "stripe", 0.55
            # 棕球
            if center_r > center_g and center_g > center_b and center_v < 180 and center_s < 100:
                rg = center_r / max(center_g, 1)
                if 1.05 < rg < 1.20:
                    return "半棕", "stripe", 0.50
            # 黄球
            if center_g > 0 and abs(center_r - center_g) < center_g * 0.22 and center_g > center_b * 1.06:
                return "半黄", "stripe", 0.50
            # 橙色（半橙）—— 核心修复：提高半橙识别率
            if center_r > center_g and center_g > center_b:
                rg = center_r / max(center_g, 1)
                if 1.06 < rg < 1.60:
                    return "半橙", "stripe", 0.55
            # 粉/紫
            if center_r > center_g * 1.04 and center_b > center_g * 1.04:
                if center_r > center_b:
                    return "半粉", "stripe", 0.50
                return "半紫", "stripe", 0.50
            # 花球回退：基于主导通道
            max_bgr = max(center_r, center_g, center_b)
            if max_bgr == center_r:
                return "半红", "stripe", 0.45
            elif max_bgr == center_g:
                return "半绿", "stripe", 0.45
            else:
                return "半蓝", "stripe", 0.45

        # === 全色球判定（一级严格 + 二级宽松） ===
        # 绿球
        if center_g > center_r * 1.04 and center_g > center_b * 1.04:
            return "绿球", "solid", 0.70
        # 蓝球
        if center_b > center_r * 1.06 and center_b > center_g * 1.03:
            return "蓝球", "solid", 0.70
        # 红球
        if center_r > center_g * 1.30 and center_r > center_b * 1.20:
            return "红球", "red", 0.70
        # 棕球优先于黄球：R/G温和（1.05-1.20），G>B，V偏低
        if center_r > center_g and center_g > center_b and center_v < 180 and center_s < 100:
            rg = center_r / max(center_g, 1)
            if 1.05 < rg < 1.20:
                return "棕球", "solid", 0.65
        # 黄球
        if center_g > 0 and abs(center_r - center_g) < center_g * 0.15 and center_g > center_b * 1.12:
            return "黄球", "solid", 0.70
        # 橙色
        if center_r > center_g and center_g > center_b:
            rg = center_r / max(center_g, 1)
            if 1.15 < rg < 1.55:
                return "橙球", "solid", 0.65
        # 粉/紫
        if center_r > center_g * 1.08 and center_b > center_g * 1.03:
            if center_r > center_b:
                return "粉球", "solid", 0.60
            return "紫球", "solid", 0.60

        # 二级宽松判定
        if center_b > center_r and center_b > center_g:
            return "蓝球", "solid", 0.50
        if center_g > center_r and center_g > center_b:
            return "绿球", "solid", 0.50
        if center_r > center_g * 1.04 and center_r > center_b * 1.04:
            return "红球", "red", 0.45
        if center_r > center_g and center_g > center_b and center_v < 180 and center_s < 100:
            rg = center_r / max(center_g, 1)
            if 1.05 < rg < 1.20:
                return "棕球", "solid", 0.55
        if center_g > 0 and abs(center_r - center_g) < center_g * 0.22 and center_g > center_b * 1.06:
            return "黄球", "solid", 0.50
        if center_r > center_g and center_g > center_b:
            rg = center_r / max(center_g, 1)
            if 1.06 < rg < 1.60:
                return "橙球", "solid", 0.50
        if center_r > center_g * 1.04 or center_b > center_g * 1.04:
            if center_b > center_r:
                return "蓝球", "solid", 0.45
            if center_r > center_b:
                return "红球", "red", 0.45

        # 回退
        max_bgr = max(center_r, center_g, center_b)
        if max_bgr == center_r:
            return "红球", "red", 0.40
        elif max_bgr == center_g:
            return "绿球", "solid", 0.40
        else:
            return "蓝球", "solid", 0.40


    def _refine_ball_color(self, frame: np.ndarray, cx: int, cy: int, radius: int,
                           original_name: str, original_type: str) -> Tuple[str, str, float]:
        """
        对检测到的球进行二次精细颜色分类，同时返回置信度。
        同时采样中心区域和边缘环形区域，解决：
        1. 花色球白色面朝上被误判为母球
        2. 花色球彩色面朝上被误判为全色球（如9号黄被误判为1号黄）
        引入：
        - 母球红点检测作为高置信度母球验证手段
        - 白色环形带检测区分全色球与花色球
        
        Returns:
            (color_name, ball_type, confidence) 0~1 置信度
        """
        h, w = frame.shape[:2]
        r = max(radius, 5)
        y1 = max(0, cy - r)
        y2 = min(h, cy + r)
        x1 = max(0, cx - r)
        x2 = min(w, cx + r)

        if y2 <= y1 or x2 <= x1:
            return original_name, original_type, 0.0

        # 获取球的整个区域像素
        roi = frame[y1:y2, x1:x2]
        if roi.size == 0:
            return original_name, original_type, 0.0

        roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)

        # --- 采样策略：中心区域 + 边缘环形区域 ---
        ball_h, ball_w = roi_hsv.shape[:2]
        ball_cx, ball_cy = ball_w // 2, ball_h // 2
        yy, xx = np.ogrid[:ball_h, :ball_w]
        dist_from_center = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)

        inner_r = r * 0.35  # 中心区域半径
        outer_r = r * 0.70  # 边缘区域内半径

        center_mask = dist_from_center <= inner_r
        edge_mask = (dist_from_center > outer_r) & (dist_from_center <= r)

        # 中心区域 HSV 统计
        center_pixels = roi_hsv[center_mask]
        edge_pixels = roi_hsv[edge_mask]

        center_h = np.median(center_pixels[:, 0]) if len(center_pixels) > 0 else 0
        center_s = np.median(center_pixels[:, 1]) if len(center_pixels) > 0 else 0
        center_v = np.median(center_pixels[:, 2]) if len(center_pixels) > 0 else 0

        edge_h = np.median(edge_pixels[:, 0]) if len(edge_pixels) > 0 else 0
        edge_s = np.median(edge_pixels[:, 1]) if len(edge_pixels) > 0 else 0
        edge_v = np.median(edge_pixels[:, 2]) if len(edge_pixels) > 0 else 0

        # --- BGR 颜色通道辅助（用于区分红/橙/棕） ---
        # 红色球 R/G 比值远大于 1；棕球 R/G 接近 1.0-1.3；橙色居中
        center_bgr = roi[center_mask]
        edge_bgr = roi[edge_mask]
        center_r = np.median(center_bgr[:, 2]) if len(center_bgr) > 0 else 0  # BGR 索引2=R
        center_g = np.median(center_bgr[:, 1]) if len(center_bgr) > 0 else 0  # 索引1=G
        center_b = np.median(center_bgr[:, 0]) if len(center_bgr) > 0 else 0  # 索引0=B
        edge_r = np.median(edge_bgr[:, 2]) if len(edge_bgr) > 0 else 0
        edge_g = np.median(edge_bgr[:, 1]) if len(edge_bgr) > 0 else 0
        center_rg_ratio = center_r / center_g if center_g > 0 else 999
        edge_rg_ratio = edge_r / edge_g if edge_g > 0 else 999

        # 边缘区域高饱和度像素的比例（判断边缘是否有花色）
        # ★ 修复：排除被绿色桌布反射照亮的白色像素（H 40-88, S 55-80）
        # 这些像素是被绿光照亮的白面，不是真正的有色像素
        if len(edge_pixels) > 0:
            # 真正有色：S>55 但排除被绿光照亮的假色（H40-88, S55-80）
            edge_s_gt_55 = edge_pixels[:, 1] > 55
            edge_greenlit_white = (edge_pixels[:, 0] > 40) & (edge_pixels[:, 0] <= 88) & \
                                   (edge_pixels[:, 1] > 55) & (edge_pixels[:, 1] <= 80)
            edge_true_colored = edge_s_gt_55 & (~edge_greenlit_white)
            edge_colored_ratio = np.mean(edge_true_colored)
        else:
            edge_colored_ratio = 0

        # === 快速分类：YOLO检测的球跳过昂贵的母球/花球检测 ===
        if original_name == "待识别" and original_type == "unknown":
            return self._fast_classify(center_h, center_s, center_v,
                                       center_r, center_g, center_b)

        # --- 母球红点检测（传入预计算的 roi_hsv 和 dist_from_center，避免重复 cvtColor） ---
        has_red_dots = self._has_cue_red_dots(frame, cx, cy, radius,
                                               roi_hsv=roi_hsv, dist_from_center=dist_from_center)

        # --- 白色环形带检测（区分全色球 vs 花色球） ---
        is_stripe_ball, stripe_confidence, half_white_half_color, half_white_half_color_strong = \
            self._has_white_band(frame, cx, cy, radius, roi_hsv=roi_hsv, dist=dist_from_center)

        # --- 边缘有颜色（供后续颜色分类使用） ---
        edge_has_color = edge_colored_ratio > 0.12
        
        # --- 母球判定：使用统一评分模型 ---
        # ★ 重构：用 _score_cue_ball 替代分散的 if-elif 排除链
        # 评分模型综合了：白色占比、红点、半白半色、边缘颜色、环形带、局部颜色浓度
        all_mask = dist_from_center <= r
        cue_score = self._score_cue_ball(
            roi_hsv, roi, dist_from_center, r,
            has_red_dots, is_stripe_ball,
            half_white_half_color, half_white_half_color_strong
        )
        
        if cue_score >= 0.50:
            # 母球确认：根据分数映射置信度
            if cue_score >= 0.80:
                confidence = 0.92
            elif cue_score >= 0.70:
                confidence = 0.85
            elif cue_score >= 0.65:
                confidence = 0.78
            elif cue_score >= 0.55:
                confidence = 0.68
            else:
                confidence = 0.58
            return "白球(母球)", "cue", confidence
        
        # ★ 母球回退守卫：即使评分 < 0.50，如果球面白色占比仍极高，也返回母球
        # 解决：母球被绿桌布染色后 S 升高 V 降低，评分偏低但仍远未达到颜色球特征
        # 此守卫确保"看起来就是白球"的球不会被错误送入颜色分支
        all_mask = dist_from_center <= r
        all_pixels_hsv_fallback = roi_hsv[all_mask]
        if len(all_pixels_hsv_fallback) > 10:
            # 超宽松白：S<100, V>105 —— 覆盖绿光染色+阴影场景
            very_loose_white_fb = np.mean((all_pixels_hsv_fallback[:, 1] < 100) & 
                                          (all_pixels_hsv_fallback[:, 2] > 105))
            # 严格有色（排除绿光照亮假色）
            s_gt_80 = all_pixels_hsv_fallback[:, 1] > 80
            greenlit_fb = (all_pixels_hsv_fallback[:, 0] > 40) & (all_pixels_hsv_fallback[:, 0] <= 88) & \
                          (all_pixels_hsv_fallback[:, 1] > 55) & (all_pixels_hsv_fallback[:, 1] <= 80)
            true_colored_fb = np.mean(s_gt_80 & (~greenlit_fb))
            # BGR 通道均衡检测：三通道差异小 → 偏白/灰
            roi_bgr_fb = roi[all_mask]
            bgr_balanced_fb = False
            if len(roi_bgr_fb) > 15:
                fb_b = np.median(roi_bgr_fb[:, 0])
                fb_g = np.median(roi_bgr_fb[:, 1])
                fb_r = np.median(roi_bgr_fb[:, 2])
                fb_max = max(fb_r, fb_g, fb_b)
                fb_min = min(fb_r, fb_g, fb_b)
                if fb_max > 0 and (fb_max - fb_min) / fb_max < 0.20:
                    bgr_balanced_fb = True
            # 守卫条件：超宽松白>75% 且 真有色<10% 且 BGR均衡
            if very_loose_white_fb > 0.75 and true_colored_fb < 0.10 and bgr_balanced_fb:
                return "白球(母球)", "cue", 0.52
        
        # 不满足母球条件，进入颜色分支
        
        # --- 全局白/色占比（供后续半白半色回退和stripe修正使用） ---
        # all_mask 已在回退守卫中定义，此处复用
        all_pixels_hsv = roi_hsv[all_mask]
        if len(all_pixels_hsv) > 10:
            global_white_ratio = np.mean((all_pixels_hsv[:, 1] < 65) & (all_pixels_hsv[:, 2] > 145))
            global_loose_white_ratio = np.mean((all_pixels_hsv[:, 1] < 80) & (all_pixels_hsv[:, 2] > 130))
            global_colored_ratio = np.mean(all_pixels_hsv[:, 1] > 50)
            global_strict_colored_ratio = np.mean(all_pixels_hsv[:, 1] > 80)
        else:
            global_white_ratio = global_loose_white_ratio = 0
            global_colored_ratio = global_strict_colored_ratio = 0

        # 黑球检测：全局暗像素占比为主，低饱和度为辅
        # 黑八球中心有白色"8"字圆点，会导致 center_v 偏高，不能只用中心亮度判断
        # 正确方式：整个球区域的暗像素占比 + 饱和度
        # 策略：使用宽松阈值 + 多重条件组合，确保不同光照下都能识别黑八
        if len(all_pixels_hsv) > 10:
            # 暗像素：V < 85（放宽，覆盖反光区域）
            dark_pixels = all_pixels_hsv[:, 2] < 85
            global_dark_ratio = np.mean(dark_pixels)
            # 较暗像素：V < 60（更严格的核心暗像素）
            very_dark_pixels = all_pixels_hsv[:, 2] < 60
            global_very_dark_ratio = np.mean(very_dark_pixels)
            # 全局低饱和度占比（S < 35）
            low_sat_pixels = all_pixels_hsv[:, 1] < 35
            global_low_sat_ratio = np.mean(low_sat_pixels)
            # 全局中位数 V 和 S
            global_median_v = np.median(all_pixels_hsv[:, 2])
            global_median_s = np.median(all_pixels_hsv[:, 1])
        else:
            global_dark_ratio = 0
            global_very_dark_ratio = 0
            global_low_sat_ratio = 0
            global_median_v = 255
            global_median_s = 255

        # 主条件：全局中位数 V < 65（整个球体暗）+ 低饱和度
        if global_median_v < 65 and global_median_s < 45:
            return "黑八", "black", 0.92
        # 条件2：核心暗像素 > 60% + 低饱和度 > 65%
        elif global_very_dark_ratio > 0.60 and global_low_sat_ratio > 0.65:
            return "黑八", "black", 0.90
        # 条件3：全局暗像素(V<85) > 72% + 低饱和度 > 65%
        elif global_dark_ratio > 0.72 and global_low_sat_ratio > 0.65:
            return "黑八", "black", 0.88
        # 条件4（放宽）：全局暗像素 > 65% + 低饱和度 > 60% + 边缘无颜色
        elif global_dark_ratio > 0.65 and global_low_sat_ratio > 0.60 and not edge_has_color:
            return "黑八", "black", 0.82
        # 条件5（进一步放宽）：中位数 V < 75 + 暗像素 > 60% + 低饱和度 > 55%
        elif global_median_v < 75 and global_dark_ratio > 0.60 and global_low_sat_ratio > 0.55:
            return "黑八", "black", 0.80
        # ★ 条件6（回退——黑八反光漏检修复）：
        # 黑八球面有反光时V偏高，导致上面5个条件都不满足。
        # 但黑八整体仍偏暗（V中位数不高），且低饱和度是黑八区别于蓝/绿球的特征。
        # 此条件捕获：整体偏暗 + 低饱和度为主 + BGR无蓝/绿色通道突出
        elif (global_median_v < 105 and global_low_sat_ratio > 0.50 and 
              global_dark_ratio > 0.40 and global_very_dark_ratio > 0.25):
            # 排除蓝/绿球特征（B通道突出=蓝球，G通道突出=绿球）
            all_roi_bgr = roi[dist_from_center <= r]
            if len(all_roi_bgr) > 10:
                rb = np.median(all_roi_bgr[:, 0])
                rg = np.median(all_roi_bgr[:, 1])
                rr = np.median(all_roi_bgr[:, 2])
                is_blue_bgr = (rg > 0 and (rb - rg) / rg > 0.04)
                is_green_bgr = (rr > 0 and (rg - rr) / rr > 0.06)
                if not is_blue_bgr and not is_green_bgr:
                    return "黑八", "black", 0.72

        # 根据色相 H 和饱和度 S 进行精细分类
        # 注意：original_type=="cue" 但没通过上方母球判定（即无红点）→ 不是真母球
        # 不应返回 "cue"，而是继续走下面的颜色分支，避免花色球白面被误判为母球
        if original_type == "black":
            return original_name, original_type, 0.85
        if original_type == "cue":
            # 白色球但无红点，不是母球，继续走颜色判定
            pass

        # 优先用边缘颜色判断（对花色球更准确），边缘无颜色时用中心
        use_h = edge_h if edge_has_color else center_h
        use_s = edge_s if edge_has_color else center_s
        use_v = edge_v if edge_has_color else center_v

        # --- 判定球的具体颜色 ---
        # if-elif 链按色相 H 排序，绿色排在黄色之前（绿色范围 40-85）
        # 因为台呢也是绿色，绿色球需要更严格的饱和度 + 中心颜色验证
        determined_name = None
        determined_type = "solid"  # 默认全色

        # 红色/橙色/棕色/黄色统一判定（H: 0-40 或 168-180）
        # 核心策略：用边缘颜色（排除高光），结合 HSV + BGR R/G
        use_rg = edge_rg_ratio if edge_has_color else center_rg_ratio

        if (use_h <= 40 or use_h >= 168) and determined_name is None:
            # ★ 棕球/黄球提前排除：在进入红球分支前先检查是否是棕球/黄球
            # 棕球在暖光下 H 可能偏低(<=5)，但 R/G 通常 < 1.4 且 S 偏低
            # 黄球在偏红光下 H 可能偏低(<=5或>=168)，但 R≈G 是稳定的黄色特征
            all_px_pre_color = roi_hsv[dist_from_center <= r]
            if len(all_px_pre_color) > 15:
                pre_rg = center_r / max(center_g, 1) if center_g > 0 else 999
                pre_median_s_all = np.median(all_px_pre_color[:, 1])
                pre_median_v_all = np.median(all_px_pre_color[:, 2])
                # 棕球特征：R/G 1.05-1.45，S偏低(<65)，V<200
                if 1.05 < pre_rg < 1.45 and pre_median_s_all < 65 and pre_median_v_all < 200:
                    # 进一步确认不是红球：红球R>>G，R/G通常>1.5
                    if pre_rg < 1.40:
                        pass  # R/G不够高 → 不进入红/橙判定，直接跳转棕球
                    # else: R/G在1.40-1.45，可能是暗红球，继续往下判断
                # 黄球特征：R≈G(0.88-1.14)，B<G*0.88
                pre_b = np.median(roi[dist_from_center <= r][:, 0]) if len(roi[dist_from_center <= r]) > 0 else 0
                if 0.88 < pre_rg < 1.14 and pre_b < center_g * 0.88 and pre_median_s_all > 40:
                    pass  # R≈G + B低 → 黄球特征，不进入红/橙分支
            
            # === 橙球优先判定（先于红球！） ===
            # ★ 修复：橙球判定提到红球之前，避免红色分支截获橙色球
            # 橙球 H 范围收紧到 5-24（覆盖纯正橙到偏黄橙），排除棕球(H<12)和黄球(H>24)
            # 分层：高饱和度全橙球 + 中饱和度半橙球（花色橙球）
            #
            # 第一层：高纯度全橙球
            # H 6-24（纯正橙区），R/G 1.18-1.55（收紧下限排除棕球），S>40（降低以覆盖半橙球/暗光橙球）
            # ★ 收紧：H上限从26→24，R/G下限从1.15→1.18，避免棕球(H12-18, R/G1.05-1.20)混入
            if (use_h > 6 and use_h <= 24) and use_rg > 1.18 and use_rg < 1.55 and use_s > 40:
                roi_bgr_o1 = roi[dist_from_center <= r]
                if len(roi_bgr_o1) > 10:
                    o1_r = np.median(roi_bgr_o1[:, 2])
                    o1_g = np.median(roi_bgr_o1[:, 1])
                    o1_b = np.median(roi_bgr_o1[:, 0])
                    # ★ 收紧黄球条件：abs(R-G)<G*0.12（从0.14收紧），应对黄球反光导致R略高
                    is_yellow_o1 = (abs(o1_r - o1_g) < o1_g * 0.12 and o1_b < o1_g * 0.85)
                    # 额外验证：全局黄色像素占比 vs 橙色像素占比
                    if not is_yellow_o1:
                        all_mask_o1 = dist_from_center <= r
                        all_px_o1 = roi_hsv[all_mask_o1]
                        if len(all_px_o1) > 10:
                            y_px_o1 = (all_px_o1[:, 0] > 22) & (all_px_o1[:, 0] <= 40) & (all_px_o1[:, 1] > 45)
                            o_px_o1 = (all_px_o1[:, 0] > 5) & (all_px_o1[:, 0] <= 22) & (all_px_o1[:, 1] > 45)
                            y_ratio_o1 = np.mean(y_px_o1)
                            o_ratio_o1 = np.mean(o_px_o1)
                            # 黄球像素占主导 → 不判橙球
                            if y_ratio_o1 > 0.08 and y_ratio_o1 > o_ratio_o1:
                                pass  # 黄球特征 → 不判橙球
                            else:
                                determined_name, determined_type = "橙球", "solid"
                        else:
                            determined_name, determined_type = "橙球", "solid"
            # 第二层：偏红橙（H 4-10），R/G 不够红球标准且偏橙特征
            # ★ 同样增加黄球排除（黄球在强红光下 H 可能降到 4-8）
            # ★ 收紧 R/G 下限从1.15→1.18，排除棕球
            elif (use_h > 4 and use_h <= 10) and use_rg > 1.18 and use_rg <= 1.55 and use_s > 40:
                roi_bgr_o2 = roi[dist_from_center <= r]
                if len(roi_bgr_o2) > 10:
                    o2_r = np.median(roi_bgr_o2[:, 2])
                    o2_g = np.median(roi_bgr_o2[:, 1])
                    o2_b = np.median(roi_bgr_o2[:, 0])
                    is_yellow_o2 = (abs(o2_r - o2_g) < o2_g * 0.12 and o2_b < o2_g * 0.85)
                    if not is_yellow_o2:
                        determined_name, determined_type = "橙球", "solid"
            # 第三层：偏黄橙（H 22-26），R/G 中等且非黄色特征
            # ★ 收紧：H上限从28→26，避免黄球(H>26)混入
            # 增加 BGR 橙/黄区分：橙球 R>G>B，黄球 R≈G 且 B 远小于 G
            elif (use_h > 22 and use_h <= 26) and use_rg > 1.15 and use_rg < 1.45 and use_s > 35:
                # BGR 辅助区分橙/黄
                roi_bgr_oy = roi[dist_from_center <= r]
                if len(roi_bgr_oy) > 10:
                    oy_r = np.median(roi_bgr_oy[:, 2])
                    oy_g = np.median(roi_bgr_oy[:, 1])
                    oy_b = np.median(roi_bgr_oy[:, 0])
                    oy_rg = oy_r / max(oy_g, 1)
                    # 橙球特征：R>G>B 且 R/G > 1.15（R明显大于G）
                    is_orange_bgr_oy = (oy_r > oy_g and oy_g > oy_b and oy_rg > 1.15)
                    # 黄球特征：R≈G（|R-G|<G*0.12）且 B 远小于 G（B<G*0.85）
                    # ★ 收紧 R≈G 条件从 0.14→0.12，应对半黄球反光
                    is_yellow_bgr_oy = (abs(oy_r - oy_g) < oy_g * 0.12 and oy_b < oy_g * 0.85)
                    # 额外：全局黄色像素占比验证
                    all_px_oy = roi_hsv[dist_from_center <= r]
                    y_px_oy = np.mean((all_px_oy[:, 0] > 22) & (all_px_oy[:, 0] <= 40) & (all_px_oy[:, 1] > 45))
                    # 橙色BGR特征明显 → 橙球；黄色BGR特征明显或黄像素占主导 → 不判橙球
                    if is_orange_bgr_oy and not is_yellow_bgr_oy and y_px_oy < 0.12:
                        determined_name, determined_type = "橙球", "solid"
            # 第四层：半橙球（橙色+白色花色球）
            # H 5-20，中饱和度 S 20-50，R/G 1.12-1.50
            # 辅助验证：全局橙色像素占比 + BGR 橙色特征
            # ★ 收紧：H上限从22→20，S下限从25→20，R/G上限从1.55→1.50
            # ★ 降低V下限从100→80，覆盖白色面朝上时V降低的情况
            elif determined_name is None and (use_h > 5 and use_h <= 20) and use_rg > 1.12 and use_rg < 1.50 and use_s > 20 and use_v > 80:
                all_mask_or = dist_from_center <= r
                all_px_or = roi_hsv[all_mask_or]
                if len(all_px_or) > 10:
                    # 全局橙色像素占比（H 5-20, S>35）—— 收紧S下限和H上限避免棕球/黄球混入
                    orange_in_ball = (all_px_or[:, 0] > 5) & (all_px_or[:, 0] <= 20) & \
                                     (all_px_or[:, 1] > 35)
                    orange_ratio = np.mean(orange_in_ball)
                    # 全局红色像素占比（对比参考）
                    red_in_or = ((all_px_or[:, 0] <= 5) | (all_px_or[:, 0] >= 168)) & \
                                (all_px_or[:, 1] > 45)
                    red_ratio_or = np.mean(red_in_or)
                    # 全局黄色像素占比（排除黄球）
                    yellow_in_or = (all_px_or[:, 0] > 18) & (all_px_or[:, 0] <= 40) & \
                                   (all_px_or[:, 1] > 45)
                    yellow_ratio_or = np.mean(yellow_in_or)
                    # 全局白色占比（半色球特征）
                    loose_white_or = np.mean((all_px_or[:, 1] < 80) & (all_px_or[:, 2] > 130))
                    # BGR 橙色验证：R>G>B，R/G 在 1.12-1.50 之间
                    roi_bgr_or = roi[all_mask_or]
                    or_r = np.median(roi_bgr_or[:, 2])
                    or_g = np.median(roi_bgr_or[:, 1])
                    or_b = np.median(roi_bgr_or[:, 0])
                    or_rg = or_r / max(or_g, 1)
                    bgr_orange_ok = (or_rg > 1.12 and or_rg < 1.50 and 
                                    or_r > or_g and or_g >= or_b * 0.95)
                    # ★ 收紧黄球排除：R≈G（|R-G|<G*0.12）且 B<G*0.85
                    # 黄色球BGR特征更明显，收紧避免误判
                    is_yellow_bgr_or = (abs(or_r - or_g) < or_g * 0.12 and or_b < or_g * 0.85)
                    # 额外：全局黄色像素占比
                    y_px_or = np.mean((all_px_or[:, 0] > 22) & (all_px_or[:, 0] <= 40) & (all_px_or[:, 1] > 45))
                    # 半橙球条件：
                    #  橙色占比 > 8% 且 橙色 > 红色占比 且 橙色 > 黄色占比
                    #  有半白半色特征 且 BGR橙色OK 且 非黄球BGR
                    is_half_orange = (orange_ratio > 0.08 and orange_ratio > red_ratio_or and 
                                     orange_ratio > yellow_ratio_or and
                                     (half_white_half_color or loose_white_or > 0.12) and
                                     bgr_orange_ok and not is_yellow_bgr_or and y_px_or < 0.12)
                    if is_half_orange:
                        determined_name, determined_type = "半橙", "stripe"


            # === 红球：分层判定，兼顾全红球和半红球（花色红球） ===
            # ★ 修复：红球 H 入口从 <=12 缩小到 <=5（纯红区），避免截获橙色
            # ★ 粉球保护：H >= 168 且 S < 60 → 可能是粉球反光，不是红球
            # 半红球（如11号球）球面白色+红色混合，R/G 被白色面稀释到 1.35-1.6
            # 需要降低 R/G 门槛并增加辅助验证
            #
            # ★ 粉球排除：如果全局粉色像素占比高于红色像素占比 → 跳过红球判定
            all_px_pre_red = roi_hsv[dist_from_center <= r]
            is_likely_pink = False
            if len(all_px_pre_red) > 15:
                pink_pre = ((all_px_pre_red[:, 0] > 148) & (all_px_pre_red[:, 0] <= 178) & 
                           (all_px_pre_red[:, 1] > 30))
                red_pre = ((all_px_pre_red[:, 0] <= 5) | (all_px_pre_red[:, 0] >= 168)) & \
                          (all_px_pre_red[:, 1] > 40)
                if np.mean(pink_pre) > np.mean(red_pre) * 1.5:
                    is_likely_pink = True  # 粉色主导 → 不是红球
            #
            # 第一层：高纯度红球（全红球，如3号球）
            # R/G>1.6, S>60, H纯红区 → 直接判全红球
            # ★ 增加粉球保护：H>=168 时需额外确认不是粉球
            if determined_name is None and not is_likely_pink and (use_h <= 5 or use_h >= 168) and use_rg > 1.6 and use_s > 60:
                # ★ 粉球排除：H>=168且S<75时，需确认不是粉色反光
                if use_h >= 168 and use_s < 75:
                    # 检查BGR：粉球R高但G和B接近，红球R高且G和B都低
                    all_roi_red1 = roi[dist_from_center <= r]
                    if len(all_roi_red1) > 10:
                        rr1 = np.median(all_roi_red1[:, 2])
                        rg1 = np.median(all_roi_red1[:, 1])
                        rb1 = np.median(all_roi_red1[:, 0])
                        # 粉球特征：G和B接近（|G-B|/R < 0.3），红球特征：G和B都远低于R
                        if abs(rg1 - rb1) / max(rr1, 1) < 0.30 and rg1 > rr1 * 0.60:
                            pass  # G/B接近+都较高 → 粉球特征，不判红球
                        else:
                            determined_name, determined_type = "红球", "red"
                else:
                    determined_name, determined_type = "红球", "red"
            #
            # 第二层：半红球（花色红球，白色面+红色面混合）
            # 特征：H纯红区(0-5, 168-180)，R/G 1.25-1.6（降低以覆盖半红球），S>40
            # 辅助验证：全局红色像素占比 + BGR 红色特征 + 排除橙色特征
            # ★ 增加粉球保护
            elif determined_name is None and not is_likely_pink and (use_h <= 5 or use_h >= 168) and use_rg > 1.25 and use_s > 40:
                all_mask_red = dist_from_center <= r
                all_px_red = roi_hsv[all_mask_red]
                if len(all_px_red) > 10:
                    # 全局红色像素占比（H 0-5 或 168-180, S>45）
                    red_in_ball = ((all_px_red[:, 0] <= 5) | (all_px_red[:, 0] >= 168)) & \
                                  (all_px_red[:, 1] > 45)
                    red_ratio = np.mean(red_in_ball)
                    # 全局橙色像素占比（排除半橙球误判为半红球）
                    orange_in_red = (all_px_red[:, 0] > 5) & (all_px_red[:, 0] <= 28) & \
                                    (all_px_red[:, 1] > 40)
                    orange_ratio_red = np.mean(orange_in_red)
                    # 全局白色占比（半色球特征）
                    loose_white_red = np.mean((all_px_red[:, 1] < 80) & (all_px_red[:, 2] > 130))
                    # BGR 红色验证：R>G 且 R>B 且 R-G 差距明显
                    roi_bgr_red = roi[all_mask_red]
                    rr_med = np.median(roi_bgr_red[:, 2])
                    rg_med = np.median(roi_bgr_red[:, 1])
                    rb_med = np.median(roi_bgr_red[:, 0])
                    bgr_red_ok = (rr_med > rg_med and rr_med > rb_med and 
                                  (rr_med - rg_med) / max(rr_med, 1) > 0.08)
                    # BGR 橙色特征：R/G 在 1.10-1.55（半橙球特征）
                    rr_rg = rr_med / max(rg_med, 1)
                    is_orange_bgr = (1.10 < rr_rg < 1.55 and rg_med > rb_med)
                    # 排除明显非红球：G>R（绿光染色）或 B>R（蓝光染色）
                    is_greenlit = rg_med > rr_med * 1.02
                    is_bluelit = rb_med > rr_med * 1.02
                    # ★ 粉球排除：粉色像素占比高于红色像素
                    pink_in_red = ((all_px_red[:, 0] > 148) & (all_px_red[:, 0] <= 178) & 
                                  (all_px_red[:, 1] > 30))
                    pink_ratio_red = np.mean(pink_in_red)
                    is_pink_dominant = pink_ratio_red > red_ratio * 1.3
                    # 半红球条件：红色占比>12% 且 红色 > 橙色占比 且 非橙色BGR特征
                    # 或 (红色占比>6% 且 BGR红色OK 且 有半白半色特征 且 非橙色)
                    is_half_red = (red_ratio > 0.12 and red_ratio > orange_ratio_red and not is_orange_bgr) or \
                                  (red_ratio > 0.06 and bgr_red_ok and 
                                   (half_white_half_color or loose_white_red > 0.15) and
                                   not is_orange_bgr)
                    if is_half_red and not is_greenlit and not is_bluelit and not is_pink_dominant:
                        determined_name, determined_type = "红球", "red"

            # === 棕球：暗/土色，R/G 低，饱和度低，亮度中等 ===
            # 棕球优先于黄球！H 22-30 是棕球常见区域
            #
            # ★ 修复：放宽 S 上限（55→80），棕色在强光照下 S 可达 60-80
            # 增加 BGR 辅助：棕球 R/G 接近 1.0-1.3（不像红球 R>>G）
            # 增加 V 中位数辅助：棕球整体偏暗
            # ★★★ 收紧入口条件：必须 H 在棕球范围(12-30) 或 BGR 显示棕球特征 ★★★
            elif (use_h > 3 and use_h <= 30) and use_rg > 1.0 and use_rg < 1.55 and use_s > 18 and use_s < 80 and use_v < 210:
                # BGR 辅助：棕球 R/G 1.0-1.4，B 低于 R 和 G
                all_mask_br = dist_from_center <= r
                all_px_br = roi_hsv[all_mask_br]
                global_median_v_br = np.median(all_px_br[:, 2]) if len(all_px_br) > 10 else use_v
                # 全局 V 中位数 < 210 才是棕色特征（不是明亮黄色）
                # ★ 额外：棕球 BGR 中 B 不应突出（不是蓝球），且 R/G 接近
                roi_bgr_br = roi[all_mask_br]
                if len(roi_bgr_br) > 10:
                    br_b = np.median(roi_bgr_br[:, 0])
                    br_g = np.median(roi_bgr_br[:, 1])
                    br_r = np.median(roi_bgr_br[:, 2])
                    br_rg = br_r / max(br_g, 1)
                    # 棕球 BGR 特征：R/G 1.0-1.45，B < G（不是蓝球），B < R（不是紫/粉色）
                    is_brown_bgr = (1.0 < br_rg < 1.45 and br_b < br_g and br_b < br_r)
                    # 排除明显黄球：R≈G(0.85-1.15) 且 V>140 且 S>55 → 黄球
                    is_likely_yellow_br = (0.85 < br_rg < 1.15 and global_median_v_br > 140 and np.median(all_px_br[:, 1]) > 55)
                    if is_brown_bgr and not is_likely_yellow_br and global_median_v_br < 210:
                        determined_name, determined_type = "棕球", "solid"
                elif global_median_v_br < 210:
                    determined_name, determined_type = "棕球", "solid"
            # 色相在橙黄区但饱和度低 → 棕球（仅当 BGR 确认棕球特征）
            elif (use_h > 12 and use_h <= 30) and use_s > 18 and use_s < 55 and use_v < 200:
                all_mask_br2 = dist_from_center <= r
                roi_bgr_br2 = roi[all_mask_br2]
                if len(roi_bgr_br2) > 10:
                    br2_b = np.median(roi_bgr_br2[:, 0])
                    br2_g = np.median(roi_bgr_br2[:, 1])
                    br2_r = np.median(roi_bgr_br2[:, 2])
                    br2_rg = br2_r / max(br2_g, 1)
                    # 棕球 BGR：R/G 1.0-1.45，B 不突出
                    if 1.0 < br2_rg < 1.45 and br2_b < br2_g and br2_b < br2_r:
                        determined_name, determined_type = "棕球", "solid"
            # H 22-30 饱和度中等（45-75）但亮度不高 → 也是棕球（不是黄球）
            elif (use_h > 22 and use_h <= 30) and use_s > 45 and use_s < 80 and use_v < 205:
                all_mask_br3 = dist_from_center <= r
                all_px_br3 = roi_hsv[all_mask_br3]
                global_median_v_br3 = np.median(all_px_br3[:, 2]) if len(all_px_br3) > 10 else use_v
                roi_bgr_br3 = roi[all_mask_br3]
                if len(roi_bgr_br3) > 10:
                    br3_b = np.median(roi_bgr_br3[:, 0])
                    br3_g = np.median(roi_bgr_br3[:, 1])
                    br3_r = np.median(roi_bgr_br3[:, 2])
                    br3_rg = br3_r / max(br3_g, 1)
                    # 棕球 BGR 验证 + 排除黄球
                    is_brown_bgr3 = (1.0 < br3_rg < 1.45 and br3_b < br3_g and br3_b < br3_r)
                    is_yellow_bgr3 = (0.85 < br3_rg < 1.15 and br3_b < br3_g * 0.88)
                    if is_brown_bgr3 and not is_yellow_bgr3 and global_median_v_br3 < 205:
                        determined_name, determined_type = "棕球", "solid"
                elif global_median_v_br3 < 205:
                    determined_name, determined_type = "棕球", "solid"

            # === 黄球：明黄，G 通道强（黄色在 BGR 中 G≈R 且远大于 B），色相黄区 ===
            # ★ 修复：降低 S 门槛（70→55），黄色在暗光/阴影下 S 可能降到 55-70
            # 分层判定：高饱和度（鲜艳黄）→ 直接判；中饱和度 → BGR 辅助
            # H 22-40（扩展黄色区），S>55，V>95，R/G 0.87-1.18
            #
            # ★★★ 母球保护：被绿光照亮的母球 H 可能偏绿偏黄(22-40)，但母球整体偏白 ★★★
            # 如果球面白色占比很高（>60%）且有色占比很低（<12%），即使H在黄区也不判黄球
            #
            # ★ 收紧 R/G 范围：0.80-1.40 → 0.87-1.18，防止橙球(R/G>1.18)和棕球(R/G 1.2-1.4)漏入
            elif (use_h > 22 and use_h <= 40) and use_s > 55 and use_v > 95 and use_rg > 0.87 and use_rg < 1.18:
                # ★ 母球保护：检查球面是否以白色为主
                all_px_yellow_guard = roi_hsv[dist_from_center <= r]
                is_white_dominant = False
                if len(all_px_yellow_guard) > 15:
                    yg_loose_white = np.mean((all_px_yellow_guard[:, 1] < 80) & 
                                             (all_px_yellow_guard[:, 2] > 130))
                    yg_true_colored = np.mean(all_px_yellow_guard[:, 1] > 65)
                    if yg_loose_white > 0.60 and yg_true_colored < 0.12:
                        is_white_dominant = True  # 母球特征 → 跳过黄球判定
                if not is_white_dominant:
                    # ★ 半白半色强证据：半黄球本身就是花色球，不能直接排除！
                    # 需要用 BGR 黄色特征二次验证，而非无条件 pass
                    if half_white_half_color_strong:
                        # 半黄球（花色球）的白色面朝上时 BGR 中 R≈G 仍成立
                        roi_bgr_ys = roi[dist_from_center <= r]
                        if len(roi_bgr_ys) > 10:
                            ys_r = np.median(roi_bgr_ys[:, 2])
                            ys_g = np.median(roi_bgr_ys[:, 1])
                            ys_b = np.median(roi_bgr_ys[:, 0])
                            # 强黄球BGR特征：R≈G 且 B<G*0.85
                            is_strong_yellow = (abs(ys_r - ys_g) < ys_g * 0.12 and ys_b < ys_g * 0.85)
                            if is_strong_yellow:
                                determined_name, determined_type = "黄球", "solid"
                            # 否则不判（可能是被绿光照亮的其他花色球）
                    else:
                        # BGR 辅助：黄色 R≈G（0.87-1.18），B<G*0.88
                        all_mask_y2 = dist_from_center <= r
                        all_px_y2 = roi_hsv[all_mask_y2]
                        if len(all_px_y2) > 10:
                            global_median_s_y2 = np.median(all_px_y2[:, 1])
                            global_median_v_y2 = np.median(all_px_y2[:, 2])
                            # 全局白色占比检查
                            loose_white_y2 = np.mean((all_px_y2[:, 1] < 75) & (all_px_y2[:, 2] > 130))
                            # 排除暗棕球：全局 S<42 且 V<125 → 棕球特征而非黄球
                            if global_median_s_y2 < 42 and global_median_v_y2 < 125:
                                pass  # 暗棕球，不判黄球
                            # 排除白色占比过高的半色球：宽松白 > 30% → 半色球特征
                            elif loose_white_y2 > 0.30 and half_white_half_color:
                                pass  # 半白半色 + 白色占比高 → 不判黄球
                            else:
                                determined_name, determined_type = "黄球", "solid"
    
            # ★ 半黄球回退：H 在 18-22 或 40-50（偏黄区边缘），但 BGR 强黄球特征
            # 半黄球白色面朝上被绿光照亮时，use_h 可能偏低(18-22)或偏高(40-50)
            # 但 BGR 中 R≈G 是稳定的黄色特征
            # ★ 增加蓝色排除：半蓝球白色面被绿光照亮后 H 也可能在此范围
            elif determined_name is None and (use_h > 18 and use_h <= 50) and use_s > 35 and use_v > 80 and use_rg > 0.87 and use_rg < 1.15:
                roi_bgr_y3 = roi[dist_from_center <= r]
                if len(roi_bgr_y3) > 10:
                    y3_r = np.median(roi_bgr_y3[:, 2])
                    y3_g = np.median(roi_bgr_y3[:, 1])
                    y3_b = np.median(roi_bgr_y3[:, 0])
                    # ★ 先排除蓝色BGR：半蓝球 B>G 且 B>R，B通道优势>0.02
                    is_blue_bgr_y3 = (y3_b > y3_g and y3_b > y3_r and 
                                      (y3_b - max(y3_r, y3_g)) / max(y3_r, 1) > 0.02)
                    if is_blue_bgr_y3:
                        pass  # B通道突出 → 半蓝球特征，不判黄球
                    else:
                        # 强黄球BGR：R≈G（|R-G|<G*0.14），B<G*0.88
                        is_yellow_bgr_y3 = (abs(y3_r - y3_g) < y3_g * 0.14 and y3_b < y3_g * 0.88)
                        if is_yellow_bgr_y3:
                            # 额外验证：全局黄色像素占比
                            all_px_y3 = roi_hsv[dist_from_center <= r]
                            y_px_ratio = np.mean((all_px_y3[:, 0] > 22) & (all_px_y3[:, 0] <= 45) & (all_px_y3[:, 1] > 45))
                            w_px_ratio = np.mean((all_px_y3[:, 1] < 70) & (all_px_y3[:, 2] > 130))
                            # 半黄球：黄色像素+白色像素混合（花色球特征）
                            # ★ 放宽：白色面朝上时黄色像素占比可能很低，降低 y_px_ratio 门槛
                            # 同时增加 BGR 强黄球特征作为替代验证
                            is_strong_yellow_bgr = (abs(y3_r - y3_g) < y3_g * 0.10 and y3_b < y3_g * 0.80)
                            if (y_px_ratio > 0.03 and w_px_ratio > 0.08) or (is_strong_yellow_bgr and y_px_ratio > 0.01 and w_px_ratio > 0.15):
                                determined_name, determined_type = "黄球", "solid"

        # 粉色（H: 150-178，在红色和紫色之间）
        # 半粉球（粉色+白色带花色球）白色面会降低整体饱和度，需要放宽阈值
        # 同时用 BGR 辅助：粉色在 BGR 中 R 通道高（R>G 且 R>B），与紫色（B也高）不同
        if determined_name is None and 150 <= use_h <= 178:
            # 第一层：高饱和度全粉球 → 直接判
            if use_s > 45:
                determined_name, determined_type = "粉球", "solid"
            # 第二层：中饱和度半粉球 → BGR + 全局粉色占比验证
            elif use_s > 28 and use_v > 50:
                # BGR 辅助：粉色 R 高，G 和 B 都低于 R
                # 紫色则是 R 和 B 都高、G 低，两者在 BGR 空间可区分
                all_mask_pink = dist_from_center <= r
                all_pink_pixels = roi_hsv[all_mask_pink]
                if len(all_pink_pixels) > 10:
                    # 检查全局是否有粉色区域（半粉球有色面朝外时）
                    pink_in_ball = ((all_pink_pixels[:, 0] > 148) & (all_pink_pixels[:, 0] <= 178) &
                                   (all_pink_pixels[:, 1] > 35))
                    pink_ratio = np.mean(pink_in_ball)
                    # BGR 通道分析
                    roi_bgr_pink = roi[all_mask_pink]
                    pr_med = np.median(roi_bgr_pink[:, 2])
                    pg_med = np.median(roi_bgr_pink[:, 1])
                    pb_med = np.median(roi_bgr_pink[:, 0])
                    # 粉色特征：R > G 且 R > B，G 和 B 相近（与紫色 B 也高不同）
                    pink_bgr_ok = (pr_med > pg_med and pr_med > pb_med and
                                   abs(pg_med - pb_med) < max(pr_med, 1) * 0.35)
                    # 粉色在 H 150-178 且 pink_ratio > 0.08 或 BGR 验证通过
                    if pink_ratio > 0.12 or (pink_ratio > 0.06 and pink_bgr_ok):
                        determined_name, determined_type = "粉球", "solid"
        # 第三层：半粉球白色面大面积朝上，导致 use_h 偏出 150-178 范围
        # 但球面仍有粉色区域（有色面在侧边/边缘），需要从全局像素中重新发现粉色
        if determined_name is None:
            all_mask_pink3 = dist_from_center <= r
            all_pink3_pixels = roi_hsv[all_mask_pink3]
            if len(all_pink3_pixels) > 20:
                # 粉色像素（宽松条件：H 148-178, S>30）
                pink3_in_ball = ((all_pink3_pixels[:, 0] > 148) & (all_pink3_pixels[:, 0] <= 178) &
                                (all_pink3_pixels[:, 1] > 30))
                pink3_ratio = np.mean(pink3_in_ball)
                # 紫色像素占比（H 128-148, S>30）
                purple3_in_ball = ((all_pink3_pixels[:, 0] > 128) & (all_pink3_pixels[:, 0] <= 148) &
                                  (all_pink3_pixels[:, 1] > 30))
                purple3_ratio = np.mean(purple3_in_ball)
                # 半白半色特征
                white3_in_ball = np.mean((all_pink3_pixels[:, 1] < 70) & (all_pink3_pixels[:, 2] > 140))
                # BGR 验证
                roi_bgr_p3 = roi[all_mask_pink3]
                p3r = np.median(roi_bgr_p3[:, 2])
                p3g = np.median(roi_bgr_p3[:, 1])
                p3b = np.median(roi_bgr_p3[:, 0])
                # 粉色BGR：R最高，B和G都低于R（与紫色B也高不同）
                p3_pink_bgr = (p3r > p3g and p3r > p3b and p3b < p3r * 0.95)
                p3_purple_bgr = (p3b > p3g and p3r > p3g and p3b > p3r * 0.80)
                # ★ 半粉球判定：粉色占比 > 8% 且 粉色占比 > 紫色占比 且 有白色+有色混合特征 且 BGR粉色特征
                if (pink3_ratio > 0.08 and pink3_ratio > purple3_ratio and 
                    (half_white_half_color or white3_in_ball > 0.10) and
                    p3_pink_bgr and not p3_purple_bgr):
                    determined_name, determined_type = "粉球", "solid"

        # === 绿色球判定（完全重写 - 引入球体光照模型） ===
        # 
        # ★ 根本性方案：不再依赖纯颜色阈值，引入物理判别维度
        # 
        # 问题本质：HSV/BGR是逐像素颜色，无法区分"绿色球"和"白球被绿桌布照亮"
        # 解决方案：球是三维物体，有从高光→本色→阴影的连续光照渐变
        #          桌布反射区域是平面的，亮度均匀无渐变
        # 通过"径向亮度梯度"来区分：真球有显著的径向V梯度，假球没有
        #
        # ★★★ 黑球反光防护：黑球在反光下H可能偏绿(35-92)，必须先排除 ★★★
        # ★ 扩展：H范围从40-88扩大到35-92，覆盖更多光照偏移场景
        # ★ 降低S入口：30→25，覆盖半绿球/暗光绿球
        # ★ 降低V入口：50→45，覆盖暗光场景
        elif 35 < use_h <= 92 and use_s > 25 and use_v > 45:
            # ★ 黑球反光排除：如果球整体偏暗，H偏绿只是反光假象
            all_mask_pre = dist_from_center <= r
            all_pixels_pre = roi_hsv[all_mask_pre]
            skip_green_for_dark = False
            if len(all_pixels_pre) > 15:
                pre_median_v = np.median(all_pixels_pre[:, 2])
                pre_median_s = np.median(all_pixels_pre[:, 1])
                pre_dark_ratio = np.mean(all_pixels_pre[:, 2] < 80)
                pre_low_sat = np.mean(all_pixels_pre[:, 1] < 40)
                if pre_median_v < 90 and pre_median_s < 45:
                    skip_green_for_dark = True
                elif pre_dark_ratio > 0.50 and pre_low_sat > 0.50:
                    skip_green_for_dark = True
            
            if not skip_green_for_dark:
                # ★★★ 入口预排除：在进入绿球判定前先排除明显的非绿球 ★★★
                # 
                # 核心问题：母球/花色球白色面被绿色桌布照亮后，H偏绿(40-88)、S>30，
                #          会误入绿色判定分支。必须在此处先做快速排除。
                #
                # ★ 最强排除：已检测到半白半色特征的球 → 直接跳过绿球判定
                # 半色球的白色面被绿光照亮后会误入绿球分支，这是"半绿误判"的根本原因
                all_mask = dist_from_center <= r
                all_pixels = roi_hsv[all_mask]
                if len(all_pixels) < 20:
                    pass  # 像素太少，无法可靠判定
                elif half_white_half_color_strong or half_white_half_color:
                    # ★ 半白半色球 → 直接跳过绿球判定，让后续半白半色回退处理
                    pass
                # ★★★ 独立宽松白半白半色检测 ★★★
                # _has_white_band 的 white_mask 使用 S<60,V>170（严格白），
                # 半色球白色面被绿光照亮后 S 60-80, V 130-170，严格白检测不到。
                # 此处用宽松白重新检测，如果检测到半白半色特征也直接跳过绿球判定。
                elif self._quick_loose_half_check(roi_hsv, all_pixels, all_mask, 
                                                    dist_from_center, r, ball_cx, ball_cy):
                    # 宽松白检测到半白半色 → 跳过绿球判定
                    pass
                else:
                    # === 快速排除：先检查是否是白球/浅色球被绿光照亮 ===
                    # 白色像素（宽松：低饱和度+高亮度，覆盖被绿光照亮的白色区域）
                    white_pixels_mask = (all_pixels[:, 1] < 55) & (all_pixels[:, 2] > 155)
                    white_ratio = np.mean(white_pixels_mask)
                    
                    # 浅色像素（S<70，V>130 — 覆盖白球/黄球/粉球等被绿光照亮）
                    light_pixels_mask = (all_pixels[:, 1] < 70) & (all_pixels[:, 2] > 130)
                    light_ratio = np.mean(light_pixels_mask)
                    
                    # BGR三通道均衡检测：真绿球G>>R且G>>B，白球被绿光照亮则三通道接近
                    roi_bgr_quick = roi[all_mask]
                    bgr_balanced = False
                    if len(roi_bgr_quick) > 15:
                        q_b = np.median(roi_bgr_quick[:, 0])
                        q_g = np.median(roi_bgr_quick[:, 1])
                        q_r = np.median(roi_bgr_quick[:, 2])
                        q_max = max(q_r, q_g, q_b)
                        q_min = min(q_r, q_g, q_b)
                        # 三通道差异小 → 偏白/灰 → 不是绿色球（绿色球G显著突出）
                        if q_max > 0 and (q_max - q_min) / q_max < 0.18:
                            bgr_balanced = True
                        # G不突出于R → 不是绿色球（绿色球G>R至少5%）
                        if q_r > 0 and (q_g - q_r) / q_r < 0.03:
                            bgr_balanced = True
                    
                    # ★★★ 其他色相区域检测 ★★★
                    # 半黄球/半蓝球：白色面被绿桌布照亮（H偏绿40-88），但有色面是黄/蓝
                    # 如果球面存在明显的非绿色有色区域 → 这是半色球，不是绿球
                    # 黄色区域：H 22-35, S>55（真正的黄色面，与绿球范围35-92不重叠）
                    yellow_pixels = (all_pixels[:, 0] > 22) & (all_pixels[:, 0] <= 35) & (all_pixels[:, 1] > 55)
                    yellow_ratio = np.mean(yellow_pixels)
                    # 蓝色区域：H 92-138, S>55（真正的蓝色面，与绿球范围35-92不重叠）
                    blue_pixels = (all_pixels[:, 0] > 92) & (all_pixels[:, 0] <= 138) & (all_pixels[:, 1] > 55)
                    blue_ratio = np.mean(blue_pixels)
                    # ★ 宽松蓝色区域：H 92-138, S>40（暗光下半蓝球S可能偏低）
                    blue_pixels_loose = (all_pixels[:, 0] > 92) & (all_pixels[:, 0] <= 138) & (all_pixels[:, 1] > 40)
                    blue_ratio_loose = np.mean(blue_pixels_loose)
                    # 红色/粉色/紫色区域：H 0-18 或 148-180, S>55
                    red_purple_pixels = ((all_pixels[:, 0] <= 18) | (all_pixels[:, 0] >= 148)) & (all_pixels[:, 1] > 55)
                    red_purple_ratio = np.mean(red_purple_pixels)
                    # 综合其他色相占比
                    other_color_ratio = yellow_ratio + blue_ratio + red_purple_ratio
                    
                    # ★★★ BGR 其他通道突出检测 ★★★
                    # 半蓝球：B通道突出；半黄球：R通道可能较高（黄=红+绿）
                    bgr_other_color = False
                    bgr_is_blue = False  # ★ 单独标记蓝色BGR特征
                    if len(roi_bgr_quick) > 15:
                        # ★ 蓝色球特征：B > G 且 B > R（放宽阈值0.06→0.03，半蓝球白色面会稀释B通道优势）
                        if q_b > 0 and (q_b - q_g) / max(q_b, 1) > 0.03:
                            bgr_other_color = True  # B通道突出 → 蓝球特征
                            bgr_is_blue = True
                        # 黄色球特征：R和G都高，B低（R/G比值接近1但不是绿球）
                        if q_r > 0 and q_g > 0 and q_b > 0:
                            rg_ratio = q_r / max(q_g, 1)
                            # 黄球：R≈G（0.85~1.15），且B显著低于R和G
                            if 0.82 < rg_ratio < 1.18 and (q_r - q_b) / max(q_r, 1) > 0.12:
                                bgr_other_color = True  # R≈G且B低 → 黄球特征
                    
                    # 快速排除：白色占比高 或 浅色占比高 或 BGR三通道均衡 → 不是绿球
                    # ★ 放宽：花球（半绿球14号）白色面占一半，白色占比可能达50%
                    skip_green_branch = False
                    if white_ratio > 0.62:
                        skip_green_branch = True  # 超过62%白色 → 白球/花色球，非绿球
                    elif light_ratio > 0.75 and white_ratio > 0.35:
                        skip_green_branch = True  # 浅色为主且有白色 → 被照亮的非绿球
                    elif bgr_balanced and white_ratio > 0.25:
                        skip_green_branch = True  # BGR均衡且有白色 → 非绿球
                    elif other_color_ratio > 0.15 and white_ratio > 0.25:
                        skip_green_branch = True  # 球面有其他颜色+白色 → 半色球，非绿球
                    elif yellow_ratio > 0.12 and light_ratio > 0.45:
                        skip_green_branch = True  # 有黄色区域+浅色 → 半黄球，非绿球
                    elif blue_ratio > 0.12 and light_ratio > 0.45:
                        skip_green_branch = True  # 有蓝色区域+浅色 → 半蓝球，非绿球
                    elif blue_ratio_loose > 0.18 and white_ratio > 0.20:
                        skip_green_branch = True  # 有宽松蓝色区域+白色 → 半蓝球，非绿球
                    elif bgr_is_blue and light_ratio > 0.30:
                        skip_green_branch = True  # BGR蓝色通道突出+有浅色 → 半蓝球，非绿球
                    elif bgr_other_color and light_ratio > 0.35:
                        skip_green_branch = True  # BGR其他通道突出+有浅色 → 非绿球
                    
                    if skip_green_branch:
                        pass  # 跳过绿色判定，进入后续颜色分支
                    else:
                        # 绿色像素（宽松：H 35-92, S>30）
                        green_loose = ((all_pixels[:, 0] > 35) & (all_pixels[:, 0] <= 92) & 
                                      (all_pixels[:, 1] > 30))
                        green_loose_ratio = np.mean(green_loose)
                        
                        # 鲜艳绿色像素（严格：H 35-92, S>65）
                        vivid_green = ((all_pixels[:, 0] > 35) & (all_pixels[:, 0] <= 92) & 
                                      (all_pixels[:, 1] > 65))
                        vivid_green_ratio = np.mean(vivid_green)
                        
                        # --- 维度2：中心 vs 边缘空间分布 ---
                        center_mask = dist_from_center <= r * 0.45
                        mid_mask = (dist_from_center > r * 0.45) & (dist_from_center <= r * 0.75)
                        edge_mask_outer = (dist_from_center > r * 0.75) & (dist_from_center <= r)
                        
                        center_px = roi_hsv[center_mask]
                        mid_px = roi_hsv[mid_mask]
                        edge_px = roi_hsv[edge_mask_outer]
                        
                        # 各区域白色占比
                        c_white = np.mean((center_px[:, 1] < 50) & (center_px[:, 2] > 170)) if len(center_px) > 5 else 0
                        m_white = np.mean((mid_px[:, 1] < 50) & (mid_px[:, 2] > 170)) if len(mid_px) > 5 else 0
                        e_white = np.mean((edge_px[:, 1] < 50) & (edge_px[:, 2] > 170)) if len(edge_px) > 5 else 0
                        
                        # 各区域绿色（H 35-92, S>30）占比
                        c_green = np.mean((center_px[:, 0] > 35) & (center_px[:, 0] <= 92) & 
                                         (center_px[:, 1] > 30)) if len(center_px) > 5 else 0
                        m_green = np.mean((mid_px[:, 0] > 35) & (mid_px[:, 0] <= 92) & 
                                         (mid_px[:, 1] > 30)) if len(mid_px) > 5 else 0
                        e_green = np.mean((edge_px[:, 0] > 35) & (edge_px[:, 0] <= 92) & 
                                         (edge_px[:, 1] > 30)) if len(edge_px) > 5 else 0
                        
                        # --- 维度3：球体光照模型验证（根本性方案） ---
                        # ★ 核心原理：球是三维物体，表面亮度从高光→本色→阴影连续变化
                        #   桌布是二维平面，亮度均匀无渐变
                        # 通过径向亮度梯度来区分：真球有显著的中心→边缘V梯度，假球没有
                        roi_gray_full = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY).astype(np.float32)
                        sphere_confidence = 0.0  # 0~1，越高越像真球
                        if roi_gray_full.size > 25:
                            bh, bw = roi_gray_full.shape[:2]
                            bcy, bcx = bh / 2.0, bw / 2.0
                            yy_full, xx_full = np.ogrid[:bh, :bw]
                            dist_full = np.sqrt((xx_full - bcx)**2 + (yy_full - bcy)**2)
                            max_dist = r * 0.92  # 排除极边缘（可能有桌布混入）
                            inner_ball = dist_full <= max_dist
                            if np.sum(inner_ball) > 15:
                                # 将像素按到中心距离分成4个等距环带
                                inner_px = roi_gray_full[(dist_full <= max_dist * 0.25) & inner_ball]
                                mid_inner_px = roi_gray_full[(dist_full > max_dist * 0.25) & (dist_full <= max_dist * 0.50) & inner_ball]
                                mid_outer_px = roi_gray_full[(dist_full > max_dist * 0.50) & (dist_full <= max_dist * 0.75) & inner_ball]
                                outer_px = roi_gray_full[(dist_full > max_dist * 0.75) & inner_ball]
                                
                                if len(inner_px) > 2 and len(outer_px) > 2:
                                    v_inner = np.median(inner_px)
                                    v_mid_inner = np.median(mid_inner_px) if len(mid_inner_px) > 2 else v_inner
                                    v_mid_outer = np.median(mid_outer_px) if len(mid_outer_px) > 2 else v_inner
                                    v_outer = np.median(outer_px)
                                    
                                    # 球体特征1：中心亮度 > 边缘亮度（高光在中心或偏上）
                                    center_to_edge_gradient = v_inner - v_outer
                                    
                                    # 球体特征2：亮度单调递减
                                    monotonic_decay = (v_inner >= v_mid_inner >= v_mid_outer >= v_outer)
                                    
                                    # 球体特征3：径向梯度强度
                                    grad_strength = abs(v_inner - v_mid_inner) + abs(v_mid_inner - v_mid_outer) + abs(v_mid_outer - v_outer)
                                    
                                    # 综合球体得分
                                    sphere_score = 0.0
                                    if center_to_edge_gradient > 20:
                                        sphere_score += 0.4
                                    elif center_to_edge_gradient > 12:
                                        sphere_score += 0.25
                                    elif center_to_edge_gradient > 6:
                                        sphere_score += 0.10
                                    
                                    if monotonic_decay:
                                        sphere_score += 0.35
                                    
                                    if grad_strength > 25:
                                        sphere_score += 0.25
                                    elif grad_strength > 12:
                                        sphere_score += 0.15
                                    
                                    sphere_confidence = min(sphere_score, 1.0)
                        
                        # --- 维度4：BGR通道验证 ---
                        roi_bgr = roi[all_mask]
                        bgr_green_boost = 0
                        if len(roi_bgr) > 10:
                            g_median = np.median(roi_bgr[:, 1])
                            r_median = np.median(roi_bgr[:, 2])
                            b_median = np.median(roi_bgr[:, 0])
                            if r_median > 0:
                                bgr_green_boost = (g_median - max(r_median, b_median)) / r_median
                        
                        # --- 维度5：与背景桌布对比 ---
                        bg_s_vs_ball = 0
                        ball_vs_bg_similar = False
                        bg_cy2, bg_cx2 = cy, cx
                        bg_r2 = r + 18
                        bg_y1, bg_y2 = max(0, bg_cy2 - bg_r2), min(h, bg_cy2 + bg_r2)
                        bg_x1, bg_x2 = max(0, bg_cx2 - bg_r2), min(w, bg_cx2 + bg_r2)
                        if bg_y2 > bg_y1 and bg_x2 > bg_x1:
                            bg_roi = frame[bg_y1:bg_y2, bg_x1:bg_x2]
                            bg_hsv = cv2.cvtColor(bg_roi, cv2.COLOR_BGR2HSV)
                            bh_bg, bw_bg = bg_hsv.shape[:2]
                            bcy_bg, bcx_bg = bh_bg // 2, bw_bg // 2
                            byy_bg, bxx_bg = np.ogrid[:bh_bg, :bw_bg]
                            bdist_bg = np.sqrt((bxx_bg - bcx_bg)**2 + (byy_bg - bcy_bg)**2)
                            bring = (bdist_bg > r + 3) & (bdist_bg <= bg_r2)
                            bg_pixels = bg_hsv[bring]
                            if len(bg_pixels) > 20:
                                ball_s_median = np.median(all_pixels[:, 1])
                                ball_h_median = np.median(all_pixels[:, 0])
                                ball_v_median = np.median(all_pixels[:, 2])
                                bg_s_median = np.median(bg_pixels[:, 1])
                                bg_h_median = np.median(bg_pixels[:, 0])
                                bg_v_median = np.median(bg_pixels[:, 2])
                                bg_s_vs_ball = ball_s_median - bg_s_median
                                if (abs(ball_h_median - bg_h_median) < 10 and
                                        abs(ball_s_median - bg_s_median) < 8 and
                                        abs(ball_v_median - bg_v_median) < 12):
                                    ball_vs_bg_similar = True
                        
                        # ============================================================
                        # ★★★ 多维度综合判定 ★★★
                        # ============================================================
                        
                        # 条件①：球体光照模型
                        sphere_ok = (sphere_confidence >= 0.40)
                        
                        # 条件②：BGR通道验证
                        bgr_strong = (bgr_green_boost > 0.08)
                        bgr_weak = (bgr_green_boost > 0.04)
                        
                        # 条件③：白色排除
                        white_excluded = (white_ratio < 0.12)
                        
                        # 条件④：中心必须有绿色
                        center_green_strong = (c_green > 0.35 and c_white < 0.30)
                        center_green_ok = (c_green > 0.20 and c_white < 0.40)
                        
                        # 条件⑤：球与背景不能太相似
                        bg_distinct = (not ball_vs_bg_similar and bg_s_vs_ball > -5)
                        
                        # 条件⑥：饱和度差值
                        sat_strong = (bg_s_vs_ball > 25)
                        sat_ok = (bg_s_vs_ball > 12)
                        
                        # 条件⑦：鲜艳绿色占比
                        vivid_strong = (vivid_green_ratio > 0.15)
                        vivid_ok = (vivid_green_ratio > 0.08)
                        
                        # ★★★ 其他色相排除条件（复用入口处的检测结果）★★★
                        # 半黄球/半蓝球：球面存在非绿色的有色区域，不应判绿球
                        other_color_excluded = (other_color_ratio > 0.05 and white_ratio > 0.05)
                        yellow_excluded = (yellow_ratio > 0.04 and light_ratio > 0.25)
                        blue_excluded = (blue_ratio > 0.04 and light_ratio > 0.25)
                        blue_loose_excluded = (blue_ratio_loose > 0.06 and light_ratio > 0.18)  # ★ 宽松蓝色排除
                        bgr_other_excluded = (bgr_other_color and light_ratio > 0.15)
                        bgr_blue_excluded = (bgr_is_blue and light_ratio > 0.12)  # ★ BGR蓝色通道突出单独排除
                        
                        # 分级判定（加入其他色相排除）
                        # ★★★ 放宽绿球判定条件，提高识别率 ★★★
                        # 条件1：强绿球特征（满足所有严格条件）
                        if (sphere_ok and bgr_strong and white_excluded and center_green_strong 
                                and bg_distinct and sat_strong and vivid_strong
                                and not other_color_excluded and not bgr_other_excluded
                                and not bgr_blue_excluded):
                            determined_name, determined_type = "绿球", "solid"
                        
                        # 条件2：中等绿球特征（放宽球体模型和BGR要求）
                        elif (sphere_confidence >= 0.25 and bgr_strong and white_excluded and center_green_ok 
                                and vivid_ok and sat_ok
                                and not other_color_excluded and not yellow_excluded 
                                and not blue_excluded and not blue_loose_excluded
                                and not bgr_other_excluded and not bgr_blue_excluded):
                            determined_name, determined_type = "绿球", "solid"
                        
                        # 条件3：BGR强绿球特征 + 鲜艳绿色占比足够（放宽球体模型）
                        elif (bgr_strong and white_excluded and center_green_ok and vivid_ok 
                                and bg_distinct and sat_ok
                                and not other_color_excluded and not bgr_other_excluded
                                and not blue_excluded and not bgr_blue_excluded):
                            determined_name, determined_type = "绿球", "solid"
                        
                        # 条件4：强球体模型 + 中等绿色特征（BGR稍弱但空间分布正确）
                        # ★ 放宽白色排除：半绿球白色面朝上时 white_ratio 可能较高
                        elif (sphere_confidence >= 0.50 and center_green_ok and white_ratio < 0.25 
                                and bg_distinct and vivid_ok and sat_ok
                                and not other_color_excluded and not bgr_other_excluded
                                and not blue_excluded and not bgr_blue_excluded):
                            determined_name, determined_type = "绿球", "solid"
                        
                    # 不满足任何等级 → determined_name 保持 None，后续分支重新识别
    
        # 黄色回退（22-40）—— ★ 严格化：防止半黄误判
        # 
        # ★ 核心修复：此回退路径在代码中位于半白半色回退之前，如果不加半白半色检测，
        # 半色球的白色面被绿光照亮后会直接在这里被判为黄球，跳过后续半白半色回退。
        #
        # ★ 新增三级防护：
        # 1. 半白半色强证据 → 直接跳过（等待半白半色回退处理）
        # 2. 白色占比高 → 跳过（半色球特征）
        # 3. 收紧 S/V 门槛 + BGR 严格验证 + 全局一致性检查
        if determined_name is None and 22 < use_h <= 40 and use_s > 50 and use_v > 95:
            # ★ 防护1：半白半色特征检测 → 如果有明显白-色混合，跳过此回退
            if half_white_half_color_strong:
                pass  # 强半白半色证据 → 等待半白半色回退处理
            elif half_white_half_color and global_loose_white_ratio > 0.10:
                pass  # 有半白半色+白色区域 → 等待半白半色回退处理
            else:
                # ★ 防护2：全局白色占比检查
                all_mask_y = dist_from_center <= r
                all_hsv_y = roi_hsv[all_mask_y]
                if len(all_hsv_y) > 10:
                    y_loose_white = np.mean((all_hsv_y[:, 1] < 75) & (all_hsv_y[:, 2] > 130))
                    if y_loose_white > 0.35:
                        pass  # 白色占比 > 35% → 半色球特征，跳过
                    else:
                        roi_bgr_y = roi[all_mask_y]
                        y_b = np.median(roi_bgr_y[:, 0])
                        y_g = np.median(roi_bgr_y[:, 1])
                        y_r = np.median(roi_bgr_y[:, 2])
                        y_median_s = np.median(all_hsv_y[:, 1])
                        y_median_v = np.median(all_hsv_y[:, 2])
                        
                        # ★ 收紧 BGR 验证：R/G 0.87-1.16，B<G*0.88
                        is_yellow_bgr = (y_r > 0 and y_g > 0 and 
                                         0.87 < y_r / y_g < 1.16 and 
                                         y_b < y_g * 0.88)
                        is_green_bgr = (y_r > 0 and (y_g - y_r) / max(y_r, 1) > 0.05)
                        # ★ 降低蓝色BGR阈值0.04→0.02：半蓝球白色面会稀释B通道优势
                        is_blue_bgr = (y_g > 0 and (y_b - y_g) / max(y_g, 1) > 0.02)
                        
                        # ★ 全局一致性检查：真黄球中心 S 和边缘 S 都应该不低
                        # 半色球白面朝上时，中心 S 低而边缘 S 高 → 全局 S 中位数仍低
                        is_dark_brown = (y_median_s < 42 and y_median_v < 118)
                        # 鲜艳黄色：边缘 S>70 且全局 S>55 且 BGR 严格匹配
                        is_vivid_yellow = (use_s > 72 and y_median_s > 55 and use_v > 115)
                        
                        if is_yellow_bgr and not is_green_bgr and not is_blue_bgr:
                            if is_vivid_yellow or not is_dark_brown:
                                determined_name, determined_type = "黄球", "solid"
        # 棕球回退：H 22-40 但 S 偏低（18-80）或 BGR 显示棕球特征 → 棕球（不是黄色）
        # ★ 修复：使用全局中位数 H 而非边缘 use_h，边缘反光可能导致 H 偏移
        # ★ 放宽 S 范围（18-80），棕色在强光下 S 可达 60-80
        if determined_name is None and 18 < use_h <= 42:
            all_mask_br2 = dist_from_center <= r
            all_px_br2 = roi_hsv[all_mask_br2]
            if len(all_px_br2) > 10:
                br_median_s = np.median(all_px_br2[:, 1])
                br_median_v = np.median(all_px_br2[:, 2])
                br_median_h = np.median(all_px_br2[:, 0])
                # BGR 辅助：棕球 R/G 1.0-1.4，B 低
                roi_bgr_br2 = roi[all_mask_br2]
                br_b = np.median(roi_bgr_br2[:, 0])
                br_g = np.median(roi_bgr_br2[:, 1])
                br_r = np.median(roi_bgr_br2[:, 2])
                br_rg = br_r / max(br_g, 1)
                # 棕球特征：H 18-42（全局中位数），S 18-80，V < 210
                # 且 R/G 1.0-1.45（不像红球 R>>G），B < G（不像蓝球）
                is_brown_h = 18 < br_median_h <= 42
                is_brown_s = 18 < br_median_s < 80
                is_brown_v = br_median_v < 210
                is_brown_rg = 1.0 < br_rg < 1.45
                is_brown_bgr = br_b < br_g  # B 不应突出（不是蓝球）
                # 排除明显黄球特征：R≈G(0.85-1.15) 且 V>140 且 S>55 → 这是黄球
                is_likely_yellow = (0.85 < br_rg < 1.15 and br_median_v > 140 and br_median_s > 55)
                if is_brown_h and is_brown_s and is_brown_v and is_brown_rg and is_brown_bgr and not is_likely_yellow:
                    determined_name, determined_type = "棕球", "solid"

        # 蓝色（88-132）—— 放在绿色回退之前，防止蓝球被绿色误判
        # 蓝球关键特征：BGR 中 B 通道高，HSV 中 H 88-132
        # ★ 修复：暗球（黑八反光）保护——全局V中位数<105且低饱和度>45%的不是蓝球
        if determined_name is None and 80 < use_h <= 138 and use_s > 30:
            # 暗球排除：黑八球面反光后H可能偏蓝(80-138)，但整体V低、S低
            # 全局中位数V<105且低饱和度(S<35)占比>45% → 黑八特征，非蓝球
            if global_median_v < 105 and global_low_sat_ratio > 0.45:
                pass  # 暗球+低饱和 → 不是蓝球
            else:
                all_mask_b = dist_from_center <= r
                all_b = roi_hsv[all_mask_b]
                if len(all_b) > 10:
                    # BGR 辅助：蓝球 B 通道 > G 通道 且 B 通道 > R 通道
                    roi_bgr_b = roi[all_mask_b]
                    b_med = np.median(roi_bgr_b[:, 0])  # B 通道
                    g_med = np.median(roi_bgr_b[:, 1])  # G 通道
                    r_med = np.median(roi_bgr_b[:, 2])  # R 通道
                    blue_bgr_boost = (b_med - max(r_med, g_med)) / max(r_med, 1)
                    # 排除与桌布颜色太接近的假球
                    is_bg_similar = False
                    bg_r2 = r + 18
                    by1, by2 = max(0, cy - bg_r2), min(h, cy + bg_r2)
                    bx1, bx2 = max(0, cx - bg_r2), min(w, cx + bg_r2)
                    if by2 > by1 and bx2 > bx1:
                        bg_roi2 = frame[by1:by2, bx1:bx2]
                        bg_hsv2 = cv2.cvtColor(bg_roi2, cv2.COLOR_BGR2HSV)
                        bh, bw2 = bg_hsv2.shape[:2]
                        bcy2, bcx2 = bh // 2, bw2 // 2
                        byy, bxx = np.ogrid[:bh, :bw2]
                        bdist = np.sqrt((bxx - bcx2)**2 + (byy - bcy2)**2)
                        bring_mask = (bdist > r + 3) & (bdist <= bg_r2)
                        bg_pixels2 = bg_hsv2[bring_mask]
                        if len(bg_pixels2) > 20:
                            ball_h_med = np.median(all_b[:, 0])
                            ball_s_med = np.median(all_b[:, 1])
                            bg_h_med = np.median(bg_pixels2[:, 0])
                            bg_s_med = np.median(bg_pixels2[:, 1])
                            if (abs(ball_h_med - bg_h_med) < 10 and abs(ball_s_med - bg_s_med) < 10):
                                is_bg_similar = True
                    # BGR B 通道优势 > 0.03 才是真蓝球（不是灰/绿色球在蓝光下）
                    if not is_bg_similar and blue_bgr_boost > 0.03:
                        determined_name, determined_type = "蓝球", "solid"

        # ★ 宽松蓝色BGR回退：半蓝球白色面被绿光照亮后 use_h 可能只有 40-88，
        # 不在常规蓝色 H 范围(80-138)内，但 BGR 中 B 通道会显著突出。
        # 此回退通过 BGR 蓝色特征 + 全局蓝色像素占比来捕获半蓝球。
        if determined_name is None and use_h > 40 and use_s > 25 and use_v > 50:
            all_mask_bloose = dist_from_center <= r
            all_bloose = roi_hsv[all_mask_bloose]
            if len(all_bloose) > 15:
                roi_bgr_bloose = roi[all_mask_bloose]
                bl_b = np.median(roi_bgr_bloose[:, 0])
                bl_g = np.median(roi_bgr_bloose[:, 1])
                bl_r = np.median(roi_bgr_bloose[:, 2])
                # BGR蓝色特征：B > G 且 B > R，B通道优势>0.04
                blue_bgr_loose = (bl_b > bl_g and bl_b > bl_r and 
                                  (bl_b - max(bl_r, bl_g)) / max(bl_r, 1) > 0.04)
                # 全局蓝色像素占比（H 88-138, S>40）
                blue_px_loose = np.mean((all_bloose[:, 0] > 88) & (all_bloose[:, 0] <= 138) & 
                                        (all_bloose[:, 1] > 40))
                # 全局白色占比（半色球特征）
                white_px_loose = np.mean((all_bloose[:, 1] < 75) & (all_bloose[:, 2] > 130))
                # 排除暗球（黑八反光）
                is_dark_ball = (np.median(all_bloose[:, 2]) < 90 and 
                               np.mean(all_bloose[:, 1] < 35) > 0.50)
                # 排除绿球特征：G通道突出
                is_green_bgr_loose = (bl_r > 0 and (bl_g - bl_r) / max(bl_r, 1) > 0.06)
                # ★ 半蓝球条件：BGR蓝色特征 + 蓝色像素 > 5% + 有白色区域（半色球特征）或蓝色像素 > 12%
                if blue_bgr_loose and not is_dark_ball and not is_green_bgr_loose:
                    if (blue_px_loose > 0.05 and white_px_loose > 0.08) or blue_px_loose > 0.12:
                        determined_name, determined_type = "蓝球", "solid"

        # ★ 半橙/半黄 BGR 回退：半橙球白色面朝上时 use_h 可能不稳定，
        # 但 BGR 中 R 通道优势（R>G 且 R/G 1.08-1.55）是稳定的橙色特征。
        # 此回退专门针对 is_stripe_ball 或 half_white_half_color 的球，
        # 在主路径和回退路径都未命中时捕获半橙/半黄球。
        if determined_name is None and (is_stripe_ball or half_white_half_color) and use_v > 50:
            all_mask_orange = dist_from_center <= r
            all_orange = roi_hsv[all_mask_orange]
            if len(all_orange) > 15:
                roi_bgr_orange = roi[all_mask_orange]
                or_r = np.median(roi_bgr_orange[:, 2])
                or_g = np.median(roi_bgr_orange[:, 1])
                or_b = np.median(roi_bgr_orange[:, 0])
                or_rg = or_r / max(or_g, 1)
                # BGR 橙色特征：R 明显 > G，R/G 1.08-1.55，G >= B*0.90（白色混合会抬升 B）
                orange_bgr_loose = (or_r > or_g and or_g >= or_b * 0.90 and 1.08 < or_rg < 1.55)
                # 全局橙色像素占比（H 5-28, S>35）—— 放宽 S 下限覆盖半橙球
                orange_px_loose = np.mean((all_orange[:, 0] > 5) & (all_orange[:, 0] <= 28) & 
                                          (all_orange[:, 1] > 35))
                # 全局黄色像素占比（对比排除）
                yellow_px_loose = np.mean((all_orange[:, 0] > 22) & (all_orange[:, 0] <= 40) & 
                                          (all_orange[:, 1] > 35))
                # 黄球 BGR 特征：R≈G 且 B 远小于 G
                yellow_bgr_loose = (abs(or_r - or_g) < or_g * 0.16 and or_b < or_g * 0.90)
                # 排除红球：R/G > 1.55
                red_bgr_loose = (or_rg > 1.55 and or_r > or_g)
                # 半橙/半黄判定：BGR 橙色/黄色特征 + 有色像素 > 5% + 非红球
                if orange_bgr_loose and not red_bgr_loose:
                    if orange_px_loose > 0.04 and (orange_px_loose > yellow_px_loose or not yellow_bgr_loose):
                        determined_name, determined_type = "橙球", "stripe"
                elif yellow_bgr_loose and not red_bgr_loose:
                    if yellow_px_loose > 0.04:
                        determined_name, determined_type = "黄球", "stripe"

        # 紫色（132-148）—— 也放在绿色回退之前
        # ★ 修复：H 上限定在 148，避免与粉色 H150-178 重叠
        if determined_name is None and 128 < use_h <= 148 and use_s > 35:
            all_mask_p = dist_from_center <= r
            all_p = roi_hsv[all_mask_p]
            if len(all_p) > 10:
                # BGR 辅助：紫球 R 和 B 通道高，G 通道低
                roi_bgr_p = roi[all_mask_p]
                pb_med = np.median(roi_bgr_p[:, 0])
                pg_med = np.median(roi_bgr_p[:, 1])
                pr_med = np.median(roi_bgr_p[:, 2])
                purple_bgr_boost = (min(pr_med, pb_med) - pg_med) / max(pg_med, 1)
                
                # 排除与边框颜色太接近的假球
                is_bg_similar = False
                bg_r3 = r + 18
                py1, py2 = max(0, cy - bg_r3), min(h, cy + bg_r3)
                px1, px2 = max(0, cx - bg_r3), min(w, cx + bg_r3)
                if py2 > py1 and px2 > px1:
                    bg_roi3 = frame[py1:py2, px1:px2]
                    bg_hsv3 = cv2.cvtColor(bg_roi3, cv2.COLOR_BGR2HSV)
                    ph, pw3 = bg_hsv3.shape[:2]
                    pcy2, pcx2 = ph // 2, pw3 // 2
                    pyy, pxx = np.ogrid[:ph, :pw3]
                    pdist = np.sqrt((pxx - pcx2)**2 + (pyy - pcy2)**2)
                    pring_mask = (pdist > r + 3) & (pdist <= bg_r3)
                    bg_pixels3 = bg_hsv3[pring_mask]
                    if len(bg_pixels3) > 20:
                        ball_h_med = np.median(all_p[:, 0])
                        ball_s_med = np.median(all_p[:, 1])
                        bg_h_med = np.median(bg_pixels3[:, 0])
                        bg_s_med = np.median(bg_pixels3[:, 1])
                        if (abs(ball_h_med - bg_h_med) < 10 and abs(ball_s_med - bg_s_med) < 10):
                            is_bg_similar = True
                
                if not is_bg_similar and purple_bgr_boost > 0.03:
                    determined_name, determined_type = "紫球", "solid"

        # 绿色回退（已禁用宽松回退 —— 宽松回退是"半绿误判"的主要来源）
        # 绿色球判定已在主分支通过铁三角验证完成，此处不再提供宽松回退
        # 如果主分支未判定为绿球，说明铁三角条件不满足，不应强行判绿

        # 蓝色/紫色再次回退（更宽松条件，针对极端光照）
        # ★ 修复：暗球保护——黑八反光后H可能偏蓝，但整体V低S低
        if determined_name is None and 80 < use_h <= 158 and use_s > 25:
            if global_median_v < 105 and global_low_sat_ratio > 0.45:
                pass  # 暗球+低饱和 → 不是蓝/紫球
            else:
                all_mask_b2 = dist_from_center <= r
                all_b2 = roi_hsv[all_mask_b2]
                if len(all_b2) > 10:
                    roi_bgr_b2 = roi[all_mask_b2]
                    b2_med = np.median(roi_bgr_b2[:, 0])
                    g2_med = np.median(roi_bgr_b2[:, 1])
                    r2_med = np.median(roi_bgr_b2[:, 2])
                    blue_vs_green = (b2_med - g2_med) / max(r2_med, 1)
                    purple_vs_green = (min(r2_med, b2_med) - g2_med) / max(g2_med, 1)
                    if use_h <= 138 and blue_vs_green > 0.06:
                        determined_name, determined_type = "蓝球", "solid"
                    elif 138 < use_h <= 148 and purple_vs_green > 0.04:
                        determined_name, determined_type = "紫球", "solid"

        # 半白半色球颜色提取回退（半粉球等花色球白色面朝上时，常规判定可能失败）
        # 当球有明显白-色混合特征，但上面所有颜色判定都失败时，
        # 从球面有色像素中提取真实色相进行判定
        # ★ 修复：入口条件增加宽松白和严格有色的判断
        # 半色球白色面被绿光照亮后，global_white_ratio(S<65)偏低，改用宽松白
        half_color_entry = (half_white_half_color or 
                           (0.10 < global_loose_white_ratio < 0.92 and global_colored_ratio > 0.05) or
                           (0.08 < global_loose_white_ratio < 0.95 and global_strict_colored_ratio > 0.03))
        if determined_name is None and half_color_entry:
            all_pixels = roi_hsv[dist_from_center <= r]
            if len(all_pixels) > 20:
                # ★★★ 核心修复：排除被绿色桌布照亮的白色面像素 ★★★
                # 半色球的白色面被绿光照亮后：H 40-88, S 50-80, V 130-180
                # 这些像素不是真正的有色像素，会污染中位数统计
                # 
                # 策略：分层提取
                # 1. 高饱和度有色像素（S>80）：真正的蓝色/黄色/红色面
                # 2. 中饱和度有色像素（S 55-80）：可能是被照亮的白面，需要排除H在40-88的
                high_sat_px = all_pixels[(all_pixels[:, 1] > 80) & (all_pixels[:, 2] > 40)]
                mid_sat_px = all_pixels[(all_pixels[:, 1] > 55) & (all_pixels[:, 1] <= 80) & 
                                        (all_pixels[:, 2] > 40)]
                # 中饱和度中排除H在40-88的（被绿光照亮的白面特征）
                if len(mid_sat_px) > 0:
                    mid_sat_px = mid_sat_px[(mid_sat_px[:, 0] <= 40) | (mid_sat_px[:, 0] > 88)]
                
                # 合并真正有色像素
                if len(high_sat_px) > 0 and len(mid_sat_px) > 0:
                    colored_px = np.vstack([high_sat_px, mid_sat_px])
                elif len(high_sat_px) > 0:
                    colored_px = high_sat_px
                elif len(mid_sat_px) > 0:
                    colored_px = mid_sat_px
                else:
                    # 回退：使用原来的S>40条件
                    colored_px = all_pixels[(all_pixels[:, 1] > 40) & (all_pixels[:, 2] > 40)]
                
                if len(colored_px) > 10:
                    colored_h = np.median(colored_px[:, 0])
                    colored_s = np.median(colored_px[:, 1])
                    colored_v = np.median(colored_px[:, 2])
                    # 排除白/灰/黑（饱和度不够）
                    # ★ 降低门槛：半色球的有色面被白色面稀释，colored_s 可能只有 25-35
                    if colored_s > 22:
                        # ★ 半色球回退中判定颜色时，强制设为 stripe 类型
                        stripe_type = "stripe"
                        # 按色相判定
                        if 150 <= colored_h <= 178:
                            # BGR 辅助：粉色 vs 紫色区分
                            roi_bgr_c = roi[dist_from_center <= r]
                            if len(roi_bgr_c) > 10:
                                cr = np.median(roi_bgr_c[:, 2])
                                cg = np.median(roi_bgr_c[:, 1])
                                cb = np.median(roi_bgr_c[:, 0])
                                # 粉色：R 最高，B 和 G 接近；紫色：R 和 B 都高
                                # ★ 放宽 B/G 差异阈值 0.4→0.55：半粉球白色面朝上时 B/G 差异因白面反射增大
                                if cr > cg and cr > cb and abs(cg - cb) < max(cr, 1) * 0.55:
                                    determined_name, determined_type = "粉球", stripe_type
                        # ★ 修复：H 22-28 重叠区 → 黄球优先（真正橙球H集中在5-22）
                        elif 5 < colored_h <= 22:
                            # BGR 辅助区分红/橙/黄：橙色 R/G 1.15-1.50且R>G，红色 R/G>1.50，黄色 R≈G
                            # ★ 收紧：R/G 下限从1.10→1.15，避免黄球(R/G 1.0-1.15)误判
                            roi_bgr_or2 = roi[dist_from_center <= r]
                            if len(roi_bgr_or2) > 10:
                                or2_r = np.median(roi_bgr_or2[:, 2])
                                or2_g = np.median(roi_bgr_or2[:, 1])
                                or2_b = np.median(roi_bgr_or2[:, 0])
                                or2_rg = or2_r / max(or2_g, 1)
                                # 橙色 BGR：R/G 1.15-1.50，R>G>B（与红色 R/G>1.50 区分）
                                # ★ 收紧 R/G 下限从1.10→1.15
                                is_orange_bgr2 = (1.15 < or2_rg < 1.50 and or2_r > or2_g and or2_g >= or2_b * 0.95)
                                # ★ 收紧黄球特征：R≈G（|R-G|<G*0.12）且 B<G*0.85
                                # 黄色球BGR特征更明显，收紧避免误判为橙色
                                is_yellow_bgr2 = (abs(or2_r - or2_g) < or2_g * 0.12 and or2_b < or2_g * 0.85)
                                # 红色 BGR：R/G > 1.50，R>G>B 或 R>B>G
                                # ★ 收紧红球门槛从1.55→1.50，避免截获橙色
                                is_red_bgr2 = (or2_rg > 1.50 and or2_r > or2_g and or2_r > or2_b)
                                # 棕色 BGR：R/G 1.0-1.20，G>B，V中等（排除棕色误判）
                                is_brown_bgr2 = (1.0 < or2_rg < 1.20 and or2_g > or2_b and colored_v < 170)
                                # ★ H 18-22 区域：黄球BGR特征优先 → 黄球（橙球H集中在5-18）
                                if is_yellow_bgr2 and 18 < colored_h <= 22:
                                    determined_name, determined_type = "黄球", stripe_type
                                # 优先橙色：BGR橙色特征明显 且 非黄球/非红球/非棕球
                                elif is_orange_bgr2 and not is_red_bgr2 and not is_yellow_bgr2 and not is_brown_bgr2:
                                    determined_name, determined_type = "橙球", stripe_type
                                # 橙色BGR + H偏橙(5-18) → 橙球
                                elif is_orange_bgr2 and 5 < colored_h <= 18 and not is_yellow_bgr2 and not is_brown_bgr2:
                                    determined_name, determined_type = "橙球", stripe_type
                                # 红色BGR + H偏红 → 红球
                                elif is_red_bgr2 and (colored_h <= 8 or colored_h >= 168):
                                    determined_name, determined_type = "红球", stripe_type
                                # H偏橙(8-18) + R/G不够红 + 非黄球/非棕色 → 橙球
                                elif 8 < colored_h <= 18 and not is_red_bgr2 and not is_yellow_bgr2 and not is_brown_bgr2:
                                    determined_name, determined_type = "橙球", stripe_type
                                # 棕色兜底：H 5-18, R/G 1.0-1.20, V<170
                                elif is_brown_bgr2 and colored_h <= 18:
                                    determined_name, determined_type = "棕球", stripe_type
                        # ★ 半棕球回退：H 22-50 区域，但 BGR 显示棕球特征
                        # 半棕球白色面朝上被绿光照亮时，H 可能偏黄(22-40)或偏绿(40-50)
                        # 但 BGR 中 R/G 接近 1.0-1.4 是稳定的棕球特征
                        elif 22 < colored_h <= 50 and colored_s > 18:
                            roi_bgr_br_half = roi[dist_from_center <= r]
                            if len(roi_bgr_br_half) > 10:
                                brh_b = np.median(roi_bgr_br_half[:, 0])
                                brh_g = np.median(roi_bgr_br_half[:, 1])
                                brh_r = np.median(roi_bgr_br_half[:, 2])
                                brh_rg = brh_r / max(brh_g, 1)
                                # 棕球 BGR：R/G 1.0-1.45，B 不突出
                                is_brown_half = (1.0 < brh_rg < 1.45 and brh_b < brh_g and brh_b < brh_r)
                                # 排除黄球：R≈G(0.85-1.15) 且 B<G*0.88
                                is_yellow_half = (0.85 < brh_rg < 1.15 and brh_b < brh_g * 0.88)
                                # 排除绿球：G>R 且 G>B
                                is_green_half = (brh_g > brh_r and brh_g > brh_b and (brh_g - brh_r) / max(brh_r, 1) > 0.05)
                                if is_brown_half and not is_yellow_half and not is_green_half:
                                    determined_name, determined_type = "棕球", stripe_type
                        # ★ 半绿球回退：H 40-88 区域，但 BGR 显示绿球特征
                        # 半绿球白色面朝上被绿光照亮后，colored_s 可能只有 40-70
                        elif 40 < colored_h <= 88 and colored_s > 35:
                            roi_bgr_gr_half = roi[dist_from_center <= r]
                            if len(roi_bgr_gr_half) > 10:
                                grh_b = np.median(roi_bgr_gr_half[:, 0])
                                grh_g = np.median(roi_bgr_gr_half[:, 1])
                                grh_r = np.median(roi_bgr_gr_half[:, 2])
                                # 绿球 BGR：G 显著高于 R 和 B
                                # ★ 放宽：白色面朝上时G通道优势被稀释，降低门槛
                                grh_g_boost = (grh_g - max(grh_r, grh_b)) / max(grh_r, 1)
                                # 排除蓝球：B 突出
                                grh_b_boost = (grh_b - max(grh_r, grh_g)) / max(grh_r, 1)
                                # 排除棕球：R/G 接近
                                grh_rg = grh_r / max(grh_g, 1)
                                is_brown_gr = (0.9 < grh_rg < 1.4 and grh_b < grh_g)
                                # ★ 增加 G 通道绝对值检查：即使相对优势小，G 仍可能是最高的
                                is_g_highest = (grh_g > grh_r and grh_g > grh_b)
                                # 放宽条件：g_boost > 0.02 或 G 是绝对最高通道
                                if (grh_g_boost > 0.02 or (is_g_highest and grh_g_boost > 0.01)) and not (grh_b_boost > 0.03 and grh_b > grh_g) and not is_brown_gr:
                                    determined_name, determined_type = "绿球", stripe_type
                        elif colored_h <= 5 or colored_h >= 168:
                            # ★ 半白半色回退中的红球：增加 BGR 红色验证
                            # 防止被红光照亮的非红球误判
                            roi_bgr_red2 = roi[dist_from_center <= r]
                            if len(roi_bgr_red2) > 10:
                                rr2 = np.median(roi_bgr_red2[:, 2])
                                rg2 = np.median(roi_bgr_red2[:, 1])
                                rb2 = np.median(roi_bgr_red2[:, 0])
                                # 红色BGR特征：R>G 且 R>B 且 R-G 差距明显
                                red_bgr_ok2 = (rr2 > rg2 and rr2 > rb2 and 
                                               (rr2 - rg2) / max(rr2, 1) > 0.06)
                                # ★ 排除橙色特征：R/G < 1.50 → 半橙球而非半红球（收紧避免截获橙色）
                                rr2_rg = rr2 / max(rg2, 1)
                                is_orange_bgr_r2 = (1.10 < rr2_rg < 1.50 and rg2 > rb2)
                                # 排除绿光/蓝光染色
                                is_greenlit2 = rg2 > rr2 * 1.02
                                is_bluelit2 = rb2 > rr2 * 1.02
                                if red_bgr_ok2 and not is_orange_bgr_r2 and not is_greenlit2 and not is_bluelit2:
                                    determined_name, determined_type = "红球", stripe_type
                        elif 22 < colored_h <= 40:
                            # ★ 半白半色回退中的黄/棕区分：综合饱和度+亮度+BGR
                            # ★ 修复：黄球 fall-through 增加 BGR 二次验证 + 白色占比检查
                            # 防止被绿光照亮的半色球被无条件判定为黄球
                            roi_bgr_c3 = roi[dist_from_center <= r]
                            if len(roi_bgr_c3) > 10:
                                c3_b = np.median(roi_bgr_c3[:, 0])
                                c3_g = np.median(roi_bgr_c3[:, 1])
                                c3_r = np.median(roi_bgr_c3[:, 2])
                                c3_rg = c3_r / max(c3_g, 1)
                                # 全局统计
                                all_px_c3 = roi_hsv[dist_from_center <= r]
                                c3_median_v = np.median(all_px_c3[:, 2])
                                c3_median_s = np.median(all_px_c3[:, 1])
                                # 棕球特征：R/G 1.0-1.45，S<65 或 V<140
                                # 黄球特征：R/G 0.85-1.18，S>45 或 V>130
                                if (1.0 < c3_rg < 1.45 and c3_median_s < 65) or \
                                   (1.05 < c3_rg < 1.40 and c3_median_v < 130 and c3_median_s < 70):
                                    determined_name, determined_type = "棕球", stripe_type
                                else:
                                    # ★ BGR 二次验证：防止非黄球被 fall-through 误判
                                    # 黄球必须满足：R≈G (0.85-1.18)，B<G*0.90
                                    # 且全局 S>40（排除被照亮的白色面）
                                    is_yellow_bgr_ok = (0.85 < c3_rg < 1.18 and 
                                                        c3_b < c3_g * 0.90)
                                    # 排除绿光照亮假色：全局 S<38 且 white_ratio>15%
                                    white_ratio_c3 = np.mean((all_px_c3[:, 1] < 55) & 
                                                              (all_px_c3[:, 2] > 155))
                                    is_greenlit_white = (c3_median_s < 38 and white_ratio_c3 > 0.15)
                                    if is_yellow_bgr_ok and c3_median_s > 40 and not is_greenlit_white:
                                        determined_name, determined_type = "黄球", stripe_type
                                    # 否则不判定为黄球，保持 None 进入最终回退
                        elif 40 < colored_h <= 88 and colored_s > 80:
                            # 半白半色球回退中的绿色判定：必须S>80且BGR G突出才判绿球
                            # S在50-80之间可能是被绿光照亮的非绿球，不在此判定
                            # ★ 先检查蓝色特征：如果B通道突出，优先判蓝球而非绿球
                            roi_bgr_c2 = roi[dist_from_center <= r]
                            if len(roi_bgr_c2) > 10:
                                c2_b = np.median(roi_bgr_c2[:, 0])
                                c2_g = np.median(roi_bgr_c2[:, 1])
                                c2_r = np.median(roi_bgr_c2[:, 2])
                                c2_g_boost = (c2_g - max(c2_r, c2_b)) / max(c2_r, 1)
                                c2_b_boost = (c2_b - max(c2_r, c2_g)) / max(c2_r, 1)
                                # ★ 蓝色BGR优先：B通道突出 → 半蓝球，非绿球
                                if c2_b_boost > 0.03 and c2_b > c2_g:
                                    # 确认全局有蓝色像素
                                    all_px_c2 = roi_hsv[dist_from_center <= r]
                                    blue_in_c2 = np.mean((all_px_c2[:, 0] > 88) & (all_px_c2[:, 0] <= 138) & 
                                                         (all_px_c2[:, 1] > 40))
                                    if blue_in_c2 > 0.04:
                                        determined_name, determined_type = "蓝球", stripe_type
                                    # 否则不判绿球
                                elif c2_g_boost > 0.06 and not (c2_b_boost > 0.03):
                                    determined_name, determined_type = "绿球", stripe_type
                        elif 88 < colored_h <= 138:
                            determined_name, determined_type = "蓝球", stripe_type
                        elif 138 < colored_h < 150 and colored_s > 40:
                            determined_name, determined_type = "紫球", stripe_type

        # 最终回退
        if determined_name is None:
            determined_name, determined_type = "待识别", original_type

        # --- 花色球判定修正（增强版） ---
        # ★ 斯诺克模式：不存在半色球概念，跳过所有 stripe 判定
        # 花色球特征：球面上同时存在白色区域和彩色区域
        # 以下几种情况都应判定为花色球：
        # 1. 检测到白色环形带（_has_white_band 返回 True）
        # 2. 全局半白半色（白色占比 15%-80%，且有色区域存在）
        if self.game_type == "snooker":
            # 斯诺克没有半色球，直接返回颜色判定结果
            # ★ 增强：用 BGR 通道比值修正被误判的颜色（光照导致HSV偏差大）
            # 使用 r*0.60 采样区域（排除边缘绿色桌布干扰）
            inner_r = r * 0.60
            inner_mask = dist_from_center <= inner_r
            all_bgr = roi[inner_mask]
            if len(all_bgr) > 10:
                ab = np.median(all_bgr[:, 0])
                ag = np.median(all_bgr[:, 1])
                ar = np.median(all_bgr[:, 2])
                ar_ag = ar / max(ag, 1)
                ag_ar = ag / max(ar, 1)
                ag_ab = ag / max(ab, 1)
                ab_ar = ab / max(ar, 1)
                ab_ag = ab / max(ag, 1)
                all_v = np.median(roi_hsv[inner_mask][:, 2]) if len(all_bgr) > 0 else 0
                all_s = np.median(roi_hsv[inner_mask][:, 1]) if len(all_bgr) > 0 else 0
                # 白球：高V低S
                if all_v > 155 and all_s < 65:
                    determined_name, determined_type = "白球(母球)", "cue"
                # 黑球：低V低S
                elif all_v < 85 and all_s < 55:
                    determined_name, determined_type = "黑球", "color"
                # 蓝球优先：B明显高于R和G
                elif ab_ar > 1.12 and ab_ag > 1.08 and all_s > 40:
                    determined_name, determined_type = "蓝球", "color"
                # 绿球：G明显高于R (G/R>1.10)，且G也高于B (G/B>1.10)
                elif ag_ar > 1.10 and ag_ab > 1.10 and all_s > 45:
                    determined_name, determined_type = "绿球", "color"
                # 红球：R明显高于G (R/G>1.40) 且 S>50
                elif ar_ag > 1.40 and all_s > 50:
                    determined_name, determined_type = "红球", "red"
                    determined_name, determined_type = "红球", "red"
                # 棕球：R/G在1.12-1.40之间，偏暗 (V<185)，S中等
                elif 1.12 < ar_ag < 1.40 and all_v < 185 and all_s > 40:
                    determined_name, determined_type = "棕球", "color"
                # 粉球：R/G在1.10-1.35，G和B接近(差距<25%)，饱和度偏低
                elif 1.10 < ar_ag < 1.35 and 0.80 < ag_ab < 1.25 and all_s > 30:
                    determined_name, determined_type = "粉球", "color"
                # 黄球：R≈G (0.88<R/G<1.14) 且 B远小于R和G
                elif 0.88 < ar_ag < 1.14 and ag_ab > 1.15 and all_s > 50:
                    determined_name, determined_type = "黄球", "color"
                # 默认：有颜色→红球
                elif all_s > 45:
                    determined_name, determined_type = "红球", "red"
                elif determined_name is None:
                    determined_name, determined_type = "待识别", "red"
            conf = 0.50
            if use_s > 100: conf = 0.70
            elif use_s > 70: conf = 0.55
            elif use_s > 45: conf = 0.40
            return determined_name or "待识别", determined_type, conf
        # 3. 颜色判定为"待识别"但球面上有明显白-色混合
        # 4. 边缘有色 + 中心偏白（彩色面边缘特征）
        
        # 低置信绿色标记：已被判定为绿球但实际可能是桌布误判
        # 绿球由铁三角验证，如果命中了就说明置信度足够，不需要额外标记
        is_low_conf_green = False  # 铁三角验证已保证绿球置信度
        
        # 条件A：白色环形带检测
        # ★ 修复：增加全色球保护。如果颜色已明确判定为具体颜色（如蓝球、粉球），
        # 且全局饱和度高、无明显白-色分离，不应强制改为 stripe。
        # 全色球被误判为 stripe 的根本原因是 _has_white_band 中高光/阴影导致
        # 的 half_white_half_color 误触发，已通过 solid_guard 降低 stripe_score。
        # 此处作为二次保护：如果颜色明确且饱和度高，不改为 stripe。
        if determined_type == "solid" and determined_name != "待识别" and is_stripe_ball:
            # 全色球保护检查
            protect_solid = False
            if len(all_pixels_hsv) > 20:
                all_s_median = np.median(all_pixels_hsv[:, 1])
                strict_colored = np.mean(all_pixels_hsv[:, 1] > 80)
                # 高饱和度纯色球保护
                if all_s_median > 65 and strict_colored > 0.35:
                    protect_solid = True
                # 额外：如果 global_white_ratio 很低（<15%），说明没有真正的白色区域
                if global_white_ratio < 0.15 and all_s_median > 55:
                    protect_solid = True
            if not protect_solid:
                determined_type = "stripe"
        
        # 条件B：全局白-色混合
        if determined_type == "solid" and determined_name not in ("待识别",):
            all_white = global_white_ratio
            if len(all_pixels_hsv) > 10:
                all_colored = np.mean(all_pixels_hsv[:, 1] > 50)
            else:
                all_colored = 0
            center_colored = center_s > 50
            edge_colored = edge_s > 50
            
            # 半白半色判定：白色 15%-80% + 有色区域
            if 0.15 < all_white < 0.80 and (center_colored or edge_colored or all_colored > 0.12):
                determined_type = "stripe"
            # 放宽：白色 12%-85% + 有色像素 > 8%
            elif 0.12 < all_white < 0.85 and all_colored > 0.08 and (center_colored or edge_colored):
                determined_type = "stripe"
        
        # 条件C：颜色不明但白-色混合明显 → 花色球
        # ★ 修复：必须使用严格有色(S>80)来排除被绿桌布照亮的母球
        # 母球被绿光照亮后S在50-80，不是真正的"有色"，不应被判为花色球
        if determined_name == "待识别" and determined_type != "stripe":
            all_white = global_white_ratio
            if len(all_pixels_hsv) > 10:
                all_colored = np.mean(all_pixels_hsv[:, 1] > 50)
                all_strict_colored = np.mean(all_pixels_hsv[:, 1] > 80)
            else:
                all_colored = 0
                all_strict_colored = 0
            # 宽松白+严格色混合 → 花色球；仅宽松色（S 50-80）→ 可能是被染色的白球
            if all_white > 0.15 and all_strict_colored > 0.08:
                determined_type = "stripe"
        
        # 条件D：边缘有色 + 中心低饱和度偏白 → 花色球彩色面朝上
        if determined_type == "solid" and not is_stripe_ball:
            if edge_has_color and center_s < 50 and center_v > 120:
                if len(all_pixels_hsv) > 10:
                    white_in_ball = np.mean((all_pixels_hsv[:, 1] < 55) & (all_pixels_hsv[:, 2] > 160))
                    if white_in_ball > 0.12:
                        determined_type = "stripe"

        # 置信度：根据饱和度估算
        conf = 0.50
        if use_s > 100:
            conf = 0.70
        elif use_s > 70:
            conf = 0.55
        elif use_s > 45:
            conf = 0.40
        return determined_name or "待识别", determined_type, conf

    def _create_table_mask(self, frame: np.ndarray, table_info: TableInfo) -> np.ndarray:
        """创建桌面区域掩码，轻微内缩以排除边框，但保留贴库球区域"""
        mask = np.zeros(frame.shape[:2], dtype=np.uint8)
        if len(table_info.table_corners) >= 4:
            pts = np.array(table_info.table_corners, dtype=np.int32)
            # ★ 只内缩 3%，排除棕色木质边框但保留贴库球区域
            # 之前内缩 20% 会切掉边缘球
            center = np.mean(pts, axis=0)
            shrunk_pts = (pts * 0.97 + center * 0.03).astype(np.int32)
            cv2.fillPoly(mask, [shrunk_pts], 255)
        else:
            # 没有检测到桌面，返回空掩码（不检测任何区域）
            mask = np.zeros(frame.shape[:2], dtype=np.uint8)
        return mask

    def _deduplicate_candidates(self, candidates):
        """NMS 去重：重叠球保留质量更好的（按颜色优先级），加入 IoU 检查"""
        if len(candidates) <= 1:
            return candidates

        # 颜色优先级：具体颜色 > 白球/黑球（它们可能误匹配），unknown 最低
        # ★ 修复：母球优先级应高于全色球，防止绿/蓝球把母球挤掉
        # 原优先级 solid=2 > cue=4 导致母球边缘被绿/蓝检测器抢走
        priority = {"red": 1, "cue": 2, "black": 3, "solid": 4, "unknown": 6}

        keep = []
        # 按优先级 + 半径排序
        sorted_cands = sorted(candidates, key=lambda c: (
            priority.get(c[5], 5),  # ball_type 优先
            -c[2]  # 半径大的优先
        ))

        def _cand_iou(c1, c2):
            """计算两个候选球的 IoU"""
            cx1, cy1, r1 = c1[0], c1[1], c1[2]
            cx2, cy2, r2 = c2[0], c2[1], c2[2]
            dist = np.sqrt((cx1 - cx2)**2 + (cy1 - cy2)**2)
            if dist >= r1 + r2:
                return 0.0
            if dist <= abs(r1 - r2):
                return 1.0
            d = dist
            # 防止 arccos 参数超出 [-1, 1]
            cos1 = np.clip((d**2 + r1**2 - r2**2) / (2 * d * r1), -1.0, 1.0)
            cos2 = np.clip((d**2 + r2**2 - r1**2) / (2 * d * r2), -1.0, 1.0)
            part1 = r1**2 * np.arccos(cos1)
            part2 = r2**2 * np.arccos(cos2)
            part3 = 0.5 * np.sqrt(max(0, (-d + r1 + r2) * (d + r1 - r2) * (d - r1 + r2) * (d + r1 + r2)))
            intersection = part1 + part2 - part3
            union = np.pi * r1**2 + np.pi * r2**2 - intersection
            return intersection / union if union > 0 else 0

        for cand in sorted_cands:
            cx, cy, r = cand[0], cand[1], cand[2]
            overlap = False
            for k in keep:
                kx, ky, kr = k[0], k[1], k[2]
                dist = np.sqrt((cx - kx)**2 + (cy - ky)**2)
                # ★ 进一步收紧去重：中心距 < 较大半径的 55%
                # 同一物理球双检测的中心距通常 < 较小半径的 40%
                if dist < max(r, kr) * 0.55:
                    overlap = True
                    break
                # IoU > 0.10 也视为重叠（进一步收紧）
                iou = _cand_iou(cand, k)
                if iou > 0.10:
                    overlap = True
                    break
            if not overlap:
                keep.append(cand)

        return keep

    def _final_dedup_balls(self, balls: List[Ball]) -> List[Ball]:
        """
        最终去重：基于球位置，如果两个球中心距离 < 较小半径的 80%，
        保留置信度更高或类型更明确的，排除"待识别"。
        额外检查 IoU（交并比）> 0.10 也视为重叠。
        ★ 严格去重：消除 HSV 多颜色范围同时检测到同一球导致的重复框。
        """
        if len(balls) <= 1:
            return balls

        # 类型优先级：具体类型 > solid > unknown
        type_priority = {"cue": 1, "black": 1, "red": 2, "solid": 3, "stripe": 3, "color": 3, "unknown": 10}

        keep = []
        # 排序：类型明确度 > 置信度
        sorted_balls = sorted(balls, key=lambda b: (
            type_priority.get(b.ball_type, 5),
            -b.confidence
        ))

        def _ball_iou(a: Ball, b: Ball) -> float:
            """计算两个球的圆形区域 IoU（交并比）"""
            dist = np.sqrt((a.x - b.x)**2 + (a.y - b.y)**2)
            ra, rb = a.radius, b.radius
            if dist >= ra + rb:
                return 0.0  # 完全不相交
            if dist <= abs(ra - rb):
                return 1.0  # 一个完全包含另一个
            # 两圆相交面积计算
            d = dist
            r1, r2 = ra, rb
            cos1 = np.clip((d**2 + r1**2 - r2**2) / (2 * d * r1), -1.0, 1.0)
            cos2 = np.clip((d**2 + r2**2 - r1**2) / (2 * d * r2), -1.0, 1.0)
            part1 = r1**2 * np.arccos(cos1)
            part2 = r2**2 * np.arccos(cos2)
            part3 = 0.5 * np.sqrt(max(0, (-d + r1 + r2) * (d + r1 - r2) * (d - r1 + r2) * (d + r1 + r2)))
            intersection = part1 + part2 - part3
            union = np.pi * r1**2 + np.pi * r2**2 - intersection
            return intersection / union if union > 0 else 0

        for ball in sorted_balls:
            overlap = False
            for k in keep:
                dist = np.sqrt((ball.x - k.x)**2 + (ball.y - k.y)**2)
                max_r = max(ball.radius, k.radius)
                # ★ 进一步收紧去重：中心距离 < 较大半径的 55%
                if dist < max_r * 0.55:
                    overlap = True
                    break
                # IoU > 0.10 也视为重叠（收紧到 0.10 防止"粉+紫"双重标记）
                iou = _ball_iou(ball, k)
                if iou > 0.10:
                    overlap = True
                    break
            if not overlap:
                keep.append(ball)

        return keep

    def _limit_red_balls(self, frame: np.ndarray, balls: List[Ball]) -> List[Ball]:
        """
        中式八球中全红球最多只有 2 颗（3号和11号），其余被误标为"红球"的
        通常是半色球（如棕/橙/紫色球在特定光照下被误判）。
        
        策略：当红球超过 2 颗时，按"红色置信度"排序，只保留前 2 颗，
        其余降级为 "solid" 类型并标注为"待识别"。
        
        ★ 斯诺克模式：不限制红球数量（斯诺克有15颗红球）
        """
        red_balls = [b for b in balls if b.ball_type == "red"]
        
        # ★ 斯诺克模式：不限制红球数量
        if self.game_type == "snooker":
            return balls
        
        if len(red_balls) <= 2:
            return balls

        # 对每颗红球计算"红色纯度"作为置信度
        # 红色纯度高 = 全红球；红色纯度低 = 半色球边缘带红
        red_scores = []
        for b in red_balls:
            score = self._calc_red_purity(frame, int(b.x), int(b.y), int(b.radius))
            red_scores.append((b, score))

        # 按红色纯度降序排列
        red_scores.sort(key=lambda x: x[1], reverse=True)

        # 保留前 2 颗（纯度最高），其余修正
        for b, score in red_scores[2:]:
            # 尝试从边缘检测真实颜色
            real_type = self._detect_true_color_from_ring(frame, int(b.x), int(b.y), int(b.radius))
            if real_type in (None, "red", "cue"):
                real_type = "solid"
            b.ball_type = real_type
            b.color_name = "待识别"
            b.color_hex = "#888888"
            b.confidence = max(0.0, min(0.5, score))  # 低置信度

        return balls

    def _calc_red_purity(self, frame: np.ndarray, cx: int, cy: int, radius: int) -> float:
        """
        计算球区域内"红色纯度"分数（0~1）。
        全红球的中心区域也应该有高红色饱和度；
        半色球可能边缘红但中心是其他颜色或白色。
        """
        h, w = frame.shape[:2]
        r = max(radius, 5)
        y1, y2 = max(0, cy - r), min(h, cy + r)
        x1, x2 = max(0, cx - r), min(w, cx + r)
        if y2 <= y1 or x2 <= x1:
            return 0.0

        roi = frame[y1:y2, x1:x2]
        roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        ball_h, ball_w = roi_hsv.shape[:2]
        ball_cx, ball_cy = ball_w // 2, ball_h // 2
        yy, xx = np.ogrid[:ball_h, :ball_w]
        dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)

        # 中心区域（半径 60% 内）
        center_mask = dist <= r * 0.6
        center_pixels = roi_hsv[center_mask]
        if len(center_pixels) < 10:
            return 0.0

        # 红色像素（H: 0-5 或 168-180，S > 60）
        # ★ 修复：红球 H 上限从 12 缩小到 5，避免橙色像素被计入红色
        red_h = (center_pixels[:, 0] <= 5) | (center_pixels[:, 0] >= 168)
        red_s = center_pixels[:, 1] > 60
        red_v = center_pixels[:, 2] > 50
        red_count = np.sum(red_h & red_s & red_v)

        # 中心区域红色占比
        center_red_ratio = red_count / len(center_pixels)

        # 边缘区域（半径 55%-100%）
        edge_mask = (dist > r * 0.55) & (dist <= r)
        edge_pixels = roi_hsv[edge_mask]
        if len(edge_pixels) < 10:
            return center_red_ratio

        edge_red_h = (edge_pixels[:, 0] <= 5) | (edge_pixels[:, 0] >= 168)
        edge_red_s = edge_pixels[:, 1] > 60
        edge_red_v = edge_pixels[:, 2] > 50
        edge_red_count = np.sum(edge_red_h & edge_red_s & edge_red_v)
        edge_red_ratio = edge_red_count / len(edge_pixels)

        # 综合分数：中心红色占比权重 0.6，边缘红色占比权重 0.4
        purity = center_red_ratio * 0.6 + edge_red_ratio * 0.4
        return min(1.0, purity)

    def _resolve_green_conflicts(self, frame: np.ndarray, balls: List[Ball]) -> List[Ball]:
        """
        绿色球冲突解决：中式八球/斯诺克中绿球最多只有 1 颗。
        
        问题场景：当花色球的白色面被绿桌布照亮后，会被误判为绿色全色球（"半绿误判"），
        导致同一画面出现多个"绿球"。
        
        策略：收集所有被判定为绿色全色球的球，按"绿色真伪置信度"排序，
        只保留置信度最高的 1 颗作为真绿球，其余修正。
        
        ★ 斯诺克模式：绿球也只有1颗（3分彩球），处理方式与中八相同
        """
        # 收集所有绿色全色球（中八 solid + 斯诺克 color 都算）
        green_balls = []
        for b in balls:
            if "绿" in (b.color_name or "") and b.ball_type in ("solid", "color"):
                green_balls.append(b)
        
        if len(green_balls) <= 1:
            return balls  # 0或1个绿球，无需处理
        
        # 对每颗绿球计算"绿色真伪置信度"
        green_scores = []
        for b in green_balls:
            score = self._calc_green_authenticity(frame, int(b.x), int(b.y), int(b.radius))
            green_scores.append((b, score))
        
        # 按绿色置信度降序排列
        green_scores.sort(key=lambda x: x[1], reverse=True)
        
        # 保留置信度最高的 1 颗，其余修正
        for b, score in green_scores[1:]:
            # 尝试从边缘检测真实颜色
            real_type = self._detect_true_color_from_ring(frame, int(b.x), int(b.y), int(b.radius))
            # ★ 斯诺克：多余绿球可能是红球被绿光误染，降为 red
            if self.game_type == "snooker" and real_type in (None, "cue", "solid", "color"):
                real_type = "red"
            elif real_type in (None, "cue", "solid"):
                real_type = "stripe"
            b.ball_type = real_type
            if real_type == "stripe":
                b.color_name = "花色球"
            elif real_type == "red":
                b.color_name = "红球"
            else:
                b.color_name = self._type_to_name(real_type)
            b.color_hex = self._type_to_hex(real_type)
            b.confidence = max(0.30, min(0.55, b.confidence))
        
        return balls
    
    def _calc_green_authenticity(self, frame: np.ndarray, cx: int, cy: int, radius: int) -> float:
        """
        计算球的"绿色真伪置信度"分数（0~1）。
        
        真绿球特征：
        - 球面绿色占比高
        - BGR 中 G 通道显著突出（G >> R 且 G >> B）
        - 白色占比低（真绿球整体是绿色，不像半色球有白色面）
        - 球面颜色均匀（不像半色球有白色+彩色混合）
        
        半绿误判特征（花色球白面被绿光照亮）：
        - 绿色像素饱和度偏低（被照亮而非本色）
        - 球面有白色区域
        - BGR 三通道差异小（偏白/灰）
        - 球面存在半白半色不对称性
        """
        h, w = frame.shape[:2]
        r = max(radius, 5)
        y1, y2 = max(0, cy - r), min(h, cy + r)
        x1, x2 = max(0, cx - r), min(w, cx + r)
        if y2 <= y1 or x2 <= x1:
            return 0.0
        
        roi = frame[y1:y2, x1:x2]
        roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        ball_h, ball_w = roi_hsv.shape[:2]
        ball_cx, ball_cy = ball_w // 2, ball_h // 2
        yy, xx = np.ogrid[:ball_h, :ball_w]
        dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)
        ball_mask = dist <= r
        
        all_pixels = roi_hsv[ball_mask]
        if len(all_pixels) < 20:
            return 0.0
        
        # 1. 绿色像素占比（严格绿：H 38-88, S>70 → 真绿球高；宽松绿：H 38-88, S>35 → 被照亮也高）
        vivid_green = ((all_pixels[:, 0] > 38) & (all_pixels[:, 0] <= 88) & 
                       (all_pixels[:, 1] > 70))
        vivid_green_ratio = np.mean(vivid_green)
        
        loose_green = ((all_pixels[:, 0] > 38) & (all_pixels[:, 0] <= 88) & 
                       (all_pixels[:, 1] > 35))
        loose_green_ratio = np.mean(loose_green)
        
        # 2. 白色占比（白球/半色球被照亮特征）
        white_pixels = (all_pixels[:, 1] < 55) & (all_pixels[:, 2] > 155)
        white_ratio = np.mean(white_pixels)
        
        loose_white_pixels = (all_pixels[:, 1] < 80) & (all_pixels[:, 2] > 130)
        loose_white_ratio = np.mean(loose_white_pixels)
        
        # 3. BGR 通道验证
        roi_bgr = roi[ball_mask]
        green_bgr_score = 0.0
        if len(roi_bgr) > 10:
            b_med = np.median(roi_bgr[:, 0])
            g_med = np.median(roi_bgr[:, 1])
            r_med = np.median(roi_bgr[:, 2])
            # G 通道突出程度
            other_max = max(r_med, b_med)
            if other_max > 0 and g_med > other_max:
                green_bgr_score = min(1.0, (g_med - other_max) / other_max * 3)
        
        # 4. 半白半色特征检测（花色球核心特征）
        is_stripe, _, hwhc, hwhc_strong = self._has_white_band(
            frame, cx, cy, r, roi_hsv=roi_hsv, dist=dist)
        
        # 5. 绿色像素饱和度中位数（真绿球饱和度高）
        green_mask = (all_pixels[:, 0] > 38) & (all_pixels[:, 0] <= 88) & (all_pixels[:, 1] > 35)
        green_pixels = all_pixels[green_mask]
        green_median_s = np.median(green_pixels[:, 1]) if len(green_pixels) > 5 else 0
        
        # 6. 全局饱和度中位数（真绿球整体饱和度高，半绿误判球被白面拉低）
        global_median_s = np.median(all_pixels[:, 1])
        
        # --- 综合评分 ---
        score = 0.0
        
        # 鲜艳绿占比（权重最高）
        if vivid_green_ratio > 0.40:
            score += 0.35
        elif vivid_green_ratio > 0.25:
            score += 0.25
        elif vivid_green_ratio > 0.15:
            score += 0.15
        elif vivid_green_ratio > 0.08:
            score += 0.08
        
        # BGR 绿色通道突出
        score += green_bgr_score * 0.25
        
        # 绿色像素饱和度
        if green_median_s > 90:
            score += 0.15
        elif green_median_s > 75:
            score += 0.10
        elif green_median_s > 60:
            score += 0.05
        
        # 全局饱和度（真绿球整体S高）
        if global_median_s > 70:
            score += 0.10
        elif global_median_s > 55:
            score += 0.05
        
        # 白色占比惩罚（半绿误判的球白色占比高）
        if white_ratio > 0.25:
            score -= 0.20
        elif white_ratio > 0.15:
            score -= 0.12
        elif white_ratio > 0.08:
            score -= 0.06
        
        if loose_white_ratio > 0.50:
            score -= 0.15
        elif loose_white_ratio > 0.35:
            score -= 0.08
        
        # 半白半色特征惩罚
        if hwhc_strong:
            score -= 0.30
        elif hwhc:
            score -= 0.18
        
        # 花色球环形带惩罚
        if is_stripe:
            score -= 0.20
        
        # 限制范围
        score = max(0.0, min(1.0, score))
        
        # 硬性排除：半白半色强证据 → 肯定是半绿误判
        if hwhc_strong and white_ratio > 0.12:
            score = min(score, 0.25)
        
        return score

    def _resolve_yellow_conflicts(self, frame: np.ndarray, balls: List[Ball]) -> List[Ball]:
        """
        黄色球冲突解决：中式八球/斯诺克中黄球最多只有 1 颗。
        
        问题场景：当花色球的黄色面被绿桌布照亮后，会被误判为黄色全色球（"半黄误判"），
        导致同一画面出现多个"黄球"。
        
        策略：收集所有被判定为黄色全色球的球，按"黄色真伪置信度"排序，
        只保留置信度最高的 1 颗作为真黄球，其余修正。
        
        ★ 斯诺克模式：黄球也只有1颗（2分彩球），处理方式与中八相同
        """
        # 收集所有黄色全色球（中八 solid + 斯诺克 color 都算）
        yellow_balls = []
        for b in balls:
            if "黄" in (b.color_name or "") and b.ball_type in ("solid", "color"):
                yellow_balls.append(b)
        
        if len(yellow_balls) <= 1:
            return balls  # 0或1个黄球，无需处理
        
        # 对每颗黄球计算"黄色真伪置信度"
        yellow_scores = []
        for b in yellow_balls:
            score = self._calc_yellow_authenticity(frame, int(b.x), int(b.y), int(b.radius))
            yellow_scores.append((b, score))
        
        # 按黄色置信度降序排列
        yellow_scores.sort(key=lambda x: x[1], reverse=True)
        
        # 保留置信度最高的 1 颗，其余修正
        for b, score in yellow_scores[1:]:
            # 尝试从边缘检测真实颜色
            real_type = self._detect_true_color_from_ring(frame, int(b.x), int(b.y), int(b.radius))
            # ★ 斯诺克：多余黄球可能是红球被光照误染，降为 red
            if self.game_type == "snooker" and real_type in (None, "cue", "solid", "color"):
                real_type = "red"
            elif real_type in (None, "cue", "solid"):
                real_type = "stripe"
            b.ball_type = real_type
            if real_type == "stripe":
                b.color_name = "花色球"
            else:
                b.color_name = self._type_to_name(real_type)
            b.color_hex = self._type_to_hex(real_type)
            b.confidence = max(0.30, min(0.55, b.confidence))
        
        return balls
    
    def _calc_yellow_authenticity(self, frame: np.ndarray, cx: int, cy: int, radius: int) -> float:
        """
        计算球的"黄色真伪置信度"分数（0~1）。
        
        真黄球特征：
        - 球面黄色占比高、饱和度高
        - BGR 中 R≈G 且 B 远小于 R/G（黄色=R+G混合，B极少）
        - 白色占比低（真黄球整体是黄色，不像半色球有白色面）
        - 球面颜色均匀（不像半色球有白色+黄色混合）
        
        半黄误判特征（花色球黄面被绿光照亮/暗光下）：
        - 黄色像素饱和度偏低
        - 球面有白色区域
        - BGR 三通道差异小（偏白/灰）
        - 球面存在半白半色不对称性
        """
        h, w = frame.shape[:2]
        r = max(radius, 5)
        y1, y2 = max(0, cy - r), min(h, cy + r)
        x1, x2 = max(0, cx - r), min(w, cx + r)
        if y2 <= y1 or x2 <= x1:
            return 0.0
        
        roi = frame[y1:y2, x1:x2]
        roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        ball_h, ball_w = roi_hsv.shape[:2]
        ball_cx, ball_cy = ball_w // 2, ball_h // 2
        yy, xx = np.ogrid[:ball_h, :ball_w]
        dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)
        ball_mask = dist <= r
        
        all_pixels = roi_hsv[ball_mask]
        if len(all_pixels) < 20:
            return 0.0
        
        # 1. 黄色像素占比（严格黄：H 22-40, S>70 → 真黄球高；宽松黄：H 22-40, S>35 → 被照亮也高）
        vivid_yellow = ((all_pixels[:, 0] > 22) & (all_pixels[:, 0] <= 40) & 
                       (all_pixels[:, 1] > 70))
        vivid_yellow_ratio = np.mean(vivid_yellow)
        
        loose_yellow = ((all_pixels[:, 0] > 22) & (all_pixels[:, 0] <= 40) & 
                       (all_pixels[:, 1] > 35))
        loose_yellow_ratio = np.mean(loose_yellow)
        
        # 2. 白色占比（白球/半色球被照亮特征）
        white_pixels = (all_pixels[:, 1] < 55) & (all_pixels[:, 2] > 155)
        white_ratio = np.mean(white_pixels)
        
        loose_white_pixels = (all_pixels[:, 1] < 80) & (all_pixels[:, 2] > 130)
        loose_white_ratio = np.mean(loose_white_pixels)
        
        # 3. BGR 通道验证：黄色 R≈G，B 远小于 R/G
        roi_bgr = roi[ball_mask]
        yellow_bgr_score = 0.0
        if len(roi_bgr) > 10:
            b_med = np.median(roi_bgr[:, 0])
            g_med = np.median(roi_bgr[:, 1])
            r_med = np.median(roi_bgr[:, 2])
            # 黄色特征：R≈G（0.85~1.18），B < G*0.90
            if r_med > 0 and g_med > 0:
                rg_ratio = r_med / g_med
                if 0.82 < rg_ratio < 1.20 and b_med < g_med * 0.90:
                    # R/G 越接近 1.0 越好，B 越低越好
                    rg_perfection = 1.0 - abs(rg_ratio - 1.0) * 2.5  # 0.82→0.55, 1.0→1.0, 1.20→0.50
                    rg_perfection = max(0.0, min(1.0, rg_perfection))
                    b_suppression = (g_med - b_med) / max(g_med, 1) * 3
                    b_suppression = max(0.0, min(1.0, b_suppression))
                    yellow_bgr_score = (rg_perfection + b_suppression) / 2.0
        
        # 4. 半白半色特征检测（花色球核心特征）
        is_stripe, _, hwhc, hwhc_strong = self._has_white_band(
            frame, cx, cy, r, roi_hsv=roi_hsv, dist=dist)
        
        # 5. 黄色像素饱和度中位数（真黄球饱和度高）
        yellow_mask = (all_pixels[:, 0] > 22) & (all_pixels[:, 0] <= 40) & (all_pixels[:, 1] > 35)
        yellow_pixels = all_pixels[yellow_mask]
        yellow_median_s = np.median(yellow_pixels[:, 1]) if len(yellow_pixels) > 5 else 0
        
        # 6. 全局饱和度中位数（真黄球整体饱和度高，半黄误判球被白面拉低）
        global_median_s = np.median(all_pixels[:, 1])
        
        # 7. 橙色/红色污染检测：真黄球不应有大量红/橙色像素
        orange_red_pixels = ((all_pixels[:, 0] <= 22) | (all_pixels[:, 0] >= 168)) & (all_pixels[:, 1] > 55)
        orange_red_ratio = np.mean(orange_red_pixels)
        
        # --- 综合评分 ---
        score = 0.0
        
        # 鲜艳黄占比（权重最高）
        if vivid_yellow_ratio > 0.40:
            score += 0.35
        elif vivid_yellow_ratio > 0.25:
            score += 0.25
        elif vivid_yellow_ratio > 0.15:
            score += 0.15
        elif vivid_yellow_ratio > 0.08:
            score += 0.08
        
        # BGR 黄色通道特征
        score += yellow_bgr_score * 0.25
        
        # 黄色像素饱和度
        if yellow_median_s > 90:
            score += 0.15
        elif yellow_median_s > 75:
            score += 0.10
        elif yellow_median_s > 60:
            score += 0.05
        
        # 全局饱和度（真黄球整体S高）
        if global_median_s > 70:
            score += 0.10
        elif global_median_s > 55:
            score += 0.05
        
        # 白色占比惩罚（半黄误判的球白色占比高）
        if white_ratio > 0.25:
            score -= 0.20
        elif white_ratio > 0.15:
            score -= 0.12
        elif white_ratio > 0.08:
            score -= 0.06
        
        if loose_white_ratio > 0.50:
            score -= 0.15
        elif loose_white_ratio > 0.35:
            score -= 0.08
        
        # 半白半色特征惩罚
        if hwhc_strong:
            score -= 0.30
        elif hwhc:
            score -= 0.18
        
        # 花色球环形带惩罚
        if is_stripe:
            score -= 0.20
        
        # 橙色/红色污染惩罚（半色球黄色面边缘混有橙色）
        if orange_red_ratio > 0.12:
            score -= 0.15
        elif orange_red_ratio > 0.06:
            score -= 0.08
        
        # 限制范围
        score = max(0.0, min(1.0, score))
        
        # 硬性排除：半白半色强证据 → 肯定是半黄误判
        if hwhc_strong and white_ratio > 0.12:
            score = min(score, 0.25)
        
        return score
    
    def _resolve_red_conflicts(self, frame: np.ndarray, balls: List[Ball]) -> List[Ball]:
        """
        红色球冲突解决：中式八球中全红球最多只有 2 颗（3号和11号）。
        
        问题场景：半红球（花色红球，如11号球）的红色面+白色面混合，
        容易被误判为橙球或棕球，导致红球识别率低。同时也可能出现
        多颗球被标为红球的情况。
        
        策略：
        1. 收集所有红色全色球(red)
        2. 当红球 > 2 颗时，按"红色真伪置信度"排序，只保留前 2 颗
        3. 其余修正为花色球(stripe)
        4. 对仍保留的红球提高置信度
        
        ★ 斯诺克模式：不限制红球数量（斯诺克有15颗红球）
        """
        red_balls = [b for b in balls if b.ball_type == "red"]
        
        # ★ 斯诺克模式：不限制红球数量
        if self.game_type == "snooker":
            return balls
        if len(red_balls) <= 2:
            return balls  # 0-2个红球，无需处理
        
        # 对每颗红球计算"红色真伪置信度"
        red_scores = []
        for b in red_balls:
            score = self._calc_red_authenticity(frame, int(b.x), int(b.y), int(b.radius))
            red_scores.append((b, score))
        
        # 按红色置信度降序排列
        red_scores.sort(key=lambda x: x[1], reverse=True)
        
        # 保留置信度最高的 2 颗，其余修正
        for b, score in red_scores[2:]:
            real_type = self._detect_true_color_from_ring(frame, int(b.x), int(b.y), int(b.radius))
            if real_type in (None, "cue", "red"):
                real_type = "stripe"
            b.ball_type = real_type
            if real_type == "stripe":
                b.color_name = "花色球"
            else:
                b.color_name = self._type_to_name(real_type)
            b.color_hex = self._type_to_hex(real_type)
            b.confidence = max(0.30, min(0.55, b.confidence))
        
        # 对被保留的红球提升置信度（说明通过了冲突解决验证）
        for b, score in red_scores[:2]:
            if score > 0.60:
                b.confidence = max(b.confidence, 0.75)
            elif score > 0.45:
                b.confidence = max(b.confidence, 0.65)
        
        return balls
    
    def _calc_red_authenticity(self, frame: np.ndarray, cx: int, cy: int, radius: int) -> float:
        """
        计算球的"红色真伪置信度"分数（0~1）。
        
        真红球特征：
        - 球面红色像素占比高、饱和度高
        - BGR 中 R 通道显著高于 G 和 B（R>>G 且 R>>B）
        - 白色占比低（真红球整体是红色，不像半色球有白色面）
        - 球面颜色均匀（不像半色球有白色+红色混合）
        
        半红误判特征（花色球红面被绿光照亮/暗光下）：
        - 红色像素饱和度偏低
        - 球面有白色区域
        - BGR 三通道差异小（偏白/灰）
        - 球面存在半白半色不对称性
        """
        h, w = frame.shape[:2]
        r = max(radius, 5)
        y1, y2 = max(0, cy - r), min(h, cy + r)
        x1, x2 = max(0, cx - r), min(w, cx + r)
        if y2 <= y1 or x2 <= x1:
            return 0.0
        
        roi = frame[y1:y2, x1:x2]
        roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        ball_h, ball_w = roi_hsv.shape[:2]
        ball_cx, ball_cy = ball_w // 2, ball_h // 2
        yy, xx = np.ogrid[:ball_h, :ball_w]
        dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)
        ball_mask = dist <= r
        
        all_pixels = roi_hsv[ball_mask]
        if len(all_pixels) < 20:
            return 0.0
        
        # 1. 红色像素占比（严格红：H 0-5 或 168-180, S>70 → 真红球高）
        # ★ 修复：红球 H 上限从 12 缩小到 5，避免橙色像素被计入红色
        vivid_red = ((all_pixels[:, 0] <= 5) | (all_pixels[:, 0] >= 168)) & \
                    (all_pixels[:, 1] > 70)
        vivid_red_ratio = np.mean(vivid_red)
        
        loose_red = ((all_pixels[:, 0] <= 5) | (all_pixels[:, 0] >= 168)) & \
                    (all_pixels[:, 1] > 40)
        loose_red_ratio = np.mean(loose_red)
        
        # 2. 白色占比（白球/半色球特征）
        white_pixels = (all_pixels[:, 1] < 55) & (all_pixels[:, 2] > 155)
        white_ratio = np.mean(white_pixels)
        
        loose_white_pixels = (all_pixels[:, 1] < 80) & (all_pixels[:, 2] > 130)
        loose_white_ratio = np.mean(loose_white_pixels)
        
        # 3. BGR 通道验证：红色 R>>G 且 R>>B
        roi_bgr = roi[ball_mask]
        red_bgr_score = 0.0
        if len(roi_bgr) > 10:
            b_med = np.median(roi_bgr[:, 0])
            g_med = np.median(roi_bgr[:, 1])
            r_med = np.median(roi_bgr[:, 2])
            if r_med > 0 and g_med > 0:
                rg_ratio = r_med / g_med
                # 红色特征：R/G > 1.25 且 R/B > 1.25
                if rg_ratio > 1.25 and b_med > 0 and r_med / b_med > 1.20:
                    # R/G 越高越好
                    rg_score = min(1.0, (rg_ratio - 1.25) / 0.75)  # 1.25→0, 1.6→0.47, 2.0→1.0
                    red_bgr_score = rg_score
        
        # 4. 半白半色特征检测（花色球核心特征）
        is_stripe, _, hwhc, hwhc_strong = self._has_white_band(
            frame, cx, cy, r, roi_hsv=roi_hsv, dist=dist)
        
        # 5. 红色像素饱和度中位数（真红球饱和度高）
        # ★ 修复：红球 H 上限从 12 缩小到 5
        red_mask = ((all_pixels[:, 0] <= 5) | (all_pixels[:, 0] >= 168)) & (all_pixels[:, 1] > 40)
        red_pixels = all_pixels[red_mask]
        red_median_s = np.median(red_pixels[:, 1]) if len(red_pixels) > 5 else 0
        
        # 6. 全局饱和度中位数（真红球整体饱和度高，半红误判球被白面拉低）
        global_median_s = np.median(all_pixels[:, 1])
        
        # 7. 橙色/黄色污染检测：真红球不应有大量橙/黄色像素
        # ★ 修复：橙色从 H>5 开始（而不是 >12）
        orange_yellow_pixels = (all_pixels[:, 0] > 5) & (all_pixels[:, 0] <= 40) & (all_pixels[:, 1] > 55)
        orange_yellow_ratio = np.mean(orange_yellow_pixels)
        
        # --- 综合评分 ---
        score = 0.0
        
        # 鲜艳红占比（权重最高）
        if vivid_red_ratio > 0.40:
            score += 0.35
        elif vivid_red_ratio > 0.25:
            score += 0.25
        elif vivid_red_ratio > 0.15:
            score += 0.15
        elif vivid_red_ratio > 0.08:
            score += 0.08
        
        # 宽松红占比
        if loose_red_ratio > 0.50:
            score += 0.15
        elif loose_red_ratio > 0.30:
            score += 0.10
        elif loose_red_ratio > 0.15:
            score += 0.05
        
        # BGR 红色通道特征
        score += red_bgr_score * 0.25
        
        # 红色像素饱和度
        if red_median_s > 90:
            score += 0.15
        elif red_median_s > 75:
            score += 0.10
        elif red_median_s > 60:
            score += 0.05
        
        # 全局饱和度（真红球整体S高）
        if global_median_s > 70:
            score += 0.10
        elif global_median_s > 55:
            score += 0.05
        
        # 白色占比惩罚（半红误判的球白色占比高）
        if white_ratio > 0.25:
            score -= 0.20
        elif white_ratio > 0.15:
            score -= 0.12
        elif white_ratio > 0.08:
            score -= 0.06
        
        if loose_white_ratio > 0.50:
            score -= 0.15
        elif loose_white_ratio > 0.35:
            score -= 0.08
        
        # 半白半色特征惩罚
        if hwhc_strong:
            score -= 0.30
        elif hwhc:
            score -= 0.18
        
        # 花色球环形带惩罚
        if is_stripe:
            score -= 0.20
        
        # 橙色/黄色污染惩罚
        if orange_yellow_ratio > 0.12:
            score -= 0.15
        elif orange_yellow_ratio > 0.06:
            score -= 0.08
        
        # 限制范围
        score = max(0.0, min(1.0, score))
        
        # 硬性排除：半白半色强证据 + 白色占比高 → 肯定是半红误判
        if hwhc_strong and white_ratio > 0.12:
            score = min(score, 0.25)
        
        return score

    def _mark_uncertain_balls(self, frame: np.ndarray, balls: List[Ball]) -> List[Ball]:
        """
        对每个球的颜色分类进行置信度评估，低置信度的球标注为"待识别"。
        
        评估维度：
        - 颜色饱和度是否足够区分
        - 中心区域和边缘区域颜色是否一致
        - 球区域内的主色调占比
        
        注意：如果球已在 _refine_ball_color 中获得置信度 ≥ 0.35，直接跳过以提升性能。
        """
        for b in balls:
            # 母球、黑八、花色球已经过严格验证，不重新评估
            # 母球无红点但白色占比高 → 保留母球（红点可能因反光不可见）
            if b.ball_type == "cue":
                # ★ 重构：使用统一的母球评分模型验证
                # 如果 confidence 已经 >= 0.65（_refine_ball_color 高置信度），直接跳过
                if b.confidence >= 0.65:
                    continue
                
                # 重新计算母球评分（当前帧的实际情况可能与之前不同）
                h, w = frame.shape[:2]
                r_cb = int(b.radius)
                y1_cb, y2_cb = max(0, int(b.y) - r_cb), min(h, int(b.y) + r_cb)
                x1_cb, x2_cb = max(0, int(b.x) - r_cb), min(w, int(b.x) + r_cb)
                
                if y2_cb > y1_cb and x2_cb > x1_cb:
                    roi_cb = frame[y1_cb:y2_cb, x1_cb:x2_cb]
                    roi_cb_hsv = cv2.cvtColor(roi_cb, cv2.COLOR_BGR2HSV)
                    cb_h, cb_w = roi_cb_hsv.shape[:2]
                    ball_cx, ball_cy = cb_w // 2, cb_h // 2
                    yy, xx = np.ogrid[:cb_h, :cb_w]
                    dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)
                    
                    has_red_dots = self._has_cue_red_dots(frame, int(b.x), int(b.y), r_cb,
                                                           roi_hsv=roi_cb_hsv, dist_from_center=dist)
                    is_stripe, _, hwhc, hwhc_strong = self._has_white_band(
                        frame, int(b.x), int(b.y), r_cb, roi_hsv=roi_cb_hsv, dist=dist)
                    cue_score = self._score_cue_ball(roi_cb_hsv, roi_cb, dist, r_cb,
                                                      has_red_dots, is_stripe, hwhc, hwhc_strong)
                    
                    if cue_score >= 0.50:
                        # 母球确认
                        b.confidence = max(b.confidence, min(0.90, cue_score + 0.15))
                    elif cue_score >= 0.30:
                        # 边界：降低置信度但不改变类型
                        b.confidence = 0.55
                    else:
                        # 不是母球：修正
                        if self.game_type == "snooker":
                            b.ball_type = "red"
                            b.color_name = "红球"
                            b.color_hex = "#D03030"
                        else:
                            b.ball_type = "stripe"
                            b.color_name = self._type_to_name("stripe")
                            b.color_hex = self._type_to_hex("stripe")
                        b.confidence = 0.45
                elif b.confidence < 0.35:
                    b.confidence = 0.65
                continue
            if b.ball_type == "black":
                # ★ 修复：如果 confidence >= 0.70（_refine_ball_color 高置信度），跳过二次验证
                # 二次验证条件与 _refine_ball_color 条件5/6有差异，会错误地把已确认黑八改为"待识别"
                if b.confidence >= 0.70:
                    continue
                # 黑八验证：使用与 _refine_ball_color 一致的宽松逻辑
                cx_b, cy_b, r_b = int(b.x), int(b.y), int(b.radius)
                bh, bw = frame.shape[:2]
                by1, by2 = max(0, cy_b - r_b), min(bh, cy_b + r_b)
                bx1, bx2 = max(0, cx_b - r_b), min(bw, cx_b + r_b)
                is_valid_black = False
                if by2 > by1 and bx2 > bx1:
                    broi = frame[by1:by2, bx1:bx2]
                    bhsv = cv2.cvtColor(broi, cv2.COLOR_BGR2HSV)
                    bhh, bww = bhsv.shape[:2]
                    bcy, bcx = bhh // 2, bww // 2
                    byy, bxx = np.ogrid[:bhh, :bww]
                    bdist = np.sqrt((bxx - bcx)**2 + (byy - bcy)**2)
                    ball_mask = bdist <= r_b
                    ball_px = bhsv[ball_mask]
                    if len(ball_px) > 10:
                        median_v = np.median(ball_px[:, 2])
                        median_s = np.median(ball_px[:, 1])
                        dark_ratio = np.mean(ball_px[:, 2] < 85)
                        very_dark_ratio = np.mean(ball_px[:, 2] < 60)
                        low_sat_ratio = np.mean(ball_px[:, 1] < 35)
                        # 主条件：全局中位数 V < 65 且 S < 45
                        if median_v < 65 and median_s < 45:
                            is_valid_black = True
                        # 条件2：核心暗像素 > 55% + 低饱和度 > 60%
                        elif very_dark_ratio > 0.55 and low_sat_ratio > 0.60:
                            is_valid_black = True
                        # 条件3：暗像素 > 65% + 低饱和度 > 60%
                        elif dark_ratio > 0.65 and low_sat_ratio > 0.60:
                            is_valid_black = True
                        # 条件4：中位数 V < 75 + 暗像素 > 55%
                        elif median_v < 75 and dark_ratio > 0.55 and low_sat_ratio > 0.55:
                            is_valid_black = True
                        # ★ 条件5（放宽）：中位数 V < 105 + 低饱和 > 50% + 暗像素 > 40%
                        # 对应 _refine_ball_color 条件5和条件6的合并放宽
                        elif (median_v < 105 and low_sat_ratio > 0.50 and 
                              dark_ratio > 0.40 and very_dark_ratio > 0.25):
                            # BGR排除蓝/绿球特征
                            broi_bgr = broi[ball_mask]
                            if len(broi_bgr) > 10:
                                rb_m = np.median(broi_bgr[:, 0])
                                rg_m = np.median(broi_bgr[:, 1])
                                rr_m = np.median(broi_bgr[:, 2])
                                is_blue = (rg_m > 0 and (rb_m - rg_m) / rg_m > 0.04)
                                is_green = (rr_m > 0 and (rg_m - rr_m) / rr_m > 0.06)
                                if not is_blue and not is_green:
                                    is_valid_black = True
                if not is_valid_black:
                    b.ball_type = "solid"
                    b.color_name = "待识别"
                    b.color_hex = "#888888"
                    b.confidence = 0.0
                elif b.confidence < 0.35:
                    b.confidence = 1.0
                continue
            if b.ball_type == "stripe":
                if b.confidence < 0.35:
                    b.confidence = 1.0
                continue

            # 已在 _refine_ball_color 中设定了足够的置信度，跳过重复计算
            if b.confidence >= 0.35:
                if b.confidence < 0.35:  # 实际上被上面 continue 了，这里做个安全检查
                    b.color_name = "待识别"
                    b.color_hex = "#888888"
                continue

            cx, cy, r = int(b.x), int(b.y), int(b.radius)
            h, w = frame.shape[:2]
            y1, y2 = max(0, cy - r), min(h, cy + r)
            x1, x2 = max(0, cx - r), min(w, cx + r)
            if y2 <= y1 or x2 <= x1:
                b.color_name = "待识别"
                b.confidence = 0.0
                continue

            roi = frame[y1:y2, x1:x2]
            roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
            ball_h, ball_w = roi_hsv.shape[:2]
            ball_cx, ball_cy = ball_w // 2, ball_h // 2
            yy, xx = np.ogrid[:ball_h, :ball_w]
            dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)

            # 中心区域
            center_mask = dist <= r * 0.4
            center_pixels = roi_hsv[center_mask]
            if len(center_pixels) < 10:
                b.color_name = "待识别"
                b.confidence = 0.0
                continue

            center_h = np.median(center_pixels[:, 0])
            center_s = np.median(center_pixels[:, 1])
            center_v = np.median(center_pixels[:, 2])

            # 边缘区域
            edge_mask = (dist > r * 0.6) & (dist <= r)
            edge_pixels = roi_hsv[edge_mask]
            edge_h = np.median(edge_pixels[:, 0]) if len(edge_pixels) > 10 else center_h
            edge_s = np.median(edge_pixels[:, 1]) if len(edge_pixels) > 10 else center_s

            # 高饱和度像素占比（整球区域）
            all_mask = dist <= r
            all_pixels = roi_hsv[all_mask]
            high_s_ratio = np.mean(all_pixels[:, 1] > 60) if len(all_pixels) > 0 else 0

            # --- 置信度评分 ---
            confidence = 0.0

            # 1. 饱和度检查（高饱和度 = 颜色明确）
            if center_s > 100:
                confidence += 0.35
            elif center_s > 70:
                confidence += 0.20
            elif center_s > 45:
                confidence += 0.10

            # 2. 中心与边缘颜色一致性
            h_diff = min(abs(center_h - edge_h), 180 - abs(center_h - edge_h))
            if h_diff < 15:
                confidence += 0.25  # 颜色一致，可能是全色球
            elif h_diff < 30:
                confidence += 0.15

            # 3. 高饱和度像素占比
            if high_s_ratio > 0.5:
                confidence += 0.25
            elif high_s_ratio > 0.25:
                confidence += 0.15
            elif high_s_ratio > 0.1:
                confidence += 0.05

            # 4. 球类型特判
            if b.ball_type == "red":
                # 红球需要更严格：中心必须有足够红色
                # ★ 修复：红球 H 上限从 12 缩小到 5
                red_in_center = ((center_h <= 5) | (center_h >= 168)) and center_s > 70
                if not red_in_center:
                    # ★ 斯诺克模式：红球较多，宽容处理（红球可能被其他球遮挡中心）
                    if self.game_type == "snooker":
                        confidence -= 0.15
                    else:
                        confidence -= 0.30  # 中八：中心不红，可能不是全红球
                else:
                    confidence += 0.10

            # 5. 绿色球特判：需要足够高的饱和度 + BGR G 通道优势
            #    防止桌布绿色区域被误判为绿球
            if "绿" in (b.color_name or ""):
                # 绿色球需要额外验证
                roi_bgr_g = roi[all_mask]
                if len(roi_bgr_g) > 10:
                    g_med = np.median(roi_bgr_g[:, 1])
                    r_med = np.median(roi_bgr_g[:, 2])
                    b_med = np.median(roi_bgr_g[:, 0])
                    green_boost = (g_med - max(r_med, b_med)) / max(r_med, 1) if r_med > 0 else 0
                else:
                    green_boost = 0
                # 绿色球验证：S>55 且 G 通道有明显优势（>0.05）才是真绿球
                if center_s < 55 or green_boost < 0.05:
                    confidence -= 0.30  # 饱和度不足或 G 通道无优势 → 可能是桌布

            b.confidence = max(0.0, min(1.0, confidence))

            # 低置信度 → 标注"待识别"
            if b.confidence < 0.35:
                # 保留原始类型信息但标注为待识别
                b.color_name = "待识别"
                b.color_hex = "#888888"

        return balls


# ============================================================
# 玩法识别器 —— 根据球的数量和颜色判断中式八球 / 斯诺克
# ============================================================

class GameTypeClassifier:
    """根据检测到的球判断玩法类型"""

    @staticmethod
    def classify(balls: List[Ball]) -> GameType:
        if not balls:
            return GameType.UNKNOWN

        total = len(balls)
        red_count = sum(1 for b in balls if b.ball_type == "red")
        color_count = sum(1 for b in balls if b.ball_type == "color")
        cue_count = sum(1 for b in balls if b.ball_type == "cue")
        solid_count = sum(1 for b in balls if b.ball_type in ("solid", "stripe"))
        black_count = sum(1 for b in balls if b.ball_type == "black")

        # 斯诺克特征：大量红球 (通常 10-15 颗) + 少量彩球 + 母球
        if red_count >= 8:
            return GameType.SNOOKER

        # 斯诺克可能红球不多但彩球特征明显
        if red_count >= 4 and color_count >= 3:
            return GameType.SNOOKER

        # 中式八球特征：15颗目标球（全色+花色+黑八）+ 母球，最多16颗
        if 7 <= total <= 18 and solid_count >= 5 and black_count >= 1:
            return GameType.CHINESE_EIGHT

        if 5 <= total <= 18 and solid_count >= 3:
            return GameType.CHINESE_EIGHT

        # 默认：球多偏斯诺克，球少偏中式八球
        if total > 18:
            return GameType.SNOOKER
        elif total <= 16:
            return GameType.CHINESE_EIGHT

        return GameType.UNKNOWN


# ============================================================
# 可视化绘制
# ============================================================

class Visualizer:
    """将识别结果绘制到帧上"""

    # 颜色映射 (BGR)
    TYPE_COLORS = {
        "cue": (255, 255, 255),
        "solid": (0, 255, 0),
        "stripe": (255, 0, 255),
        "red": (0, 0, 255),
        "color": (0, 255, 255),
        "black": (50, 50, 50),
        "unknown": (128, 128, 128),
    }

    # 球的 ball_type 到中文名称的映射（用于标注）
    TYPE_NAMES_CN = {
        "cue": "母球",
        "solid": "全色",
        "stripe": "花色",
        "red": "红球",
        "color": "彩球",
        "black": "黑八",
    }

    # 颜色名到简称的映射
    COLOR_SHORT_MAP = {
        "黄球": "黄", "蓝球": "蓝", "红球": "红", "紫球/粉球": "紫",
        "橙球": "橙", "绿球": "绿", "粉球": "粉", "黑球": "黑", "白球": "白",
        "紫球": "紫", "棕球": "棕",
    }

    @staticmethod
    def _get_ball_label(ball: Ball) -> str:
        """统一标注格式：
        全色球 → "红" / "黄" / "蓝" ...
        花色球 → "红/半红" / "黄/半黄" ...
        母球 → "母球"
        黑八 → "黑八"
        """
        color_name = ball.color_name
        ball_type = ball.ball_type
        confidence = ball.confidence

        # 母球
        if ball_type == "cue":
            return "母球"
        # 黑八
        if ball_type == "black":
            return "黑八"
        # 红球（斯诺克）
        if ball_type == "red":
            return "红" if confidence >= 0.50 else "?"
        # 斯诺克彩球
        if ball_type == "color":
            if confidence >= 0.40:
                short = color_name.split("(")[0].strip()
                return short.replace("球", "") if short else "彩"
            return "?"
        # 全色 / 花色（中式八球）
        if ball_type in ("solid", "stripe"):
            short_name = color_name.split("(")[0].strip()
            # 类型名而非具体颜色 → 无法标注具体颜色
            if short_name in ("全色球", "花色球", "待识别", "全色", "花色"):
                return "?"
            # 先查映射表
            color_short = Visualizer.COLOR_SHORT_MAP.get(short_name, None)
            if color_short is None:
                # fallback：取颜色名去掉"球"字
                color_short = short_name.replace("球", "")
                if not color_short or len(color_short) > 2:
                    color_short = "?"
            if confidence < 0.35:
                return "?"
            if ball_type == "solid":
                return color_short
            else:
                return f"半{color_short}"
        # unknown
        if color_name and color_name != "待识别" and confidence >= 0.35:
            clean = color_name.split("(")[0].strip().replace("球", "")
            return clean if clean else "?"
        return "?"

    def draw(self, frame: np.ndarray, balls: List[Ball],
             pockets: List[Pocket], table_info: TableInfo,
             game_type: str) -> np.ndarray:
        vis = frame.copy()

        # ★ 斯诺克模式：将 solid/stripe 类型修正为 color/red（避免显示"半橙""半黄"等中式八球标签）
        if game_type == "snooker":
            for b in balls:
                if b.ball_type == "solid":
                    b.ball_type = "color"
                    if "橙" in (b.color_name or ""):
                        b.color_name = "粉球"
                elif b.ball_type == "stripe":
                    b.ball_type = "red"
                    b.color_name = "红球"
                elif b.ball_type == "black":
                    b.ball_type = "color"
                    if "黑八" in (b.color_name or ""):
                        b.color_name = "黑球"

        # 1. 绘制桌面边框
        if len(table_info.table_corners) >= 4:
            pts = np.array(table_info.table_corners, dtype=np.int32)
            cv2.polylines(vis, [pts], True, (0, 255, 255), 2)

        # 2. 绘制袋口
        for p in pockets:
            cv2.circle(vis, (int(p.x), int(p.y)), int(p.radius), (255, 100, 0), 2)
            cv2.circle(vis, (int(p.x), int(p.y)), 3, (0, 100, 255), -1)
            cv2.putText(vis, f"P{p.pocket_id}", (int(p.x) - 15, int(p.y) - 15),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 150, 0), 1)

        # 3. 绘制球体（PIL 渲染中文标注）
        for b in balls:
            color = self.TYPE_COLORS.get(b.ball_type, (128, 128, 128))
            cv2.circle(vis, (int(b.x), int(b.y)), int(b.radius), color, 2)
            cv2.circle(vis, (int(b.x), int(b.y)), 2, color, -1)

            # PIL 渲染中文标注（使用缓存加速）
            label = self._get_ball_label(b)
            label_img = self._render_chinese_text_cached(label, color)
            if label_img is not None:
                lh, lw = label_img.shape[:2]
                lx = int(b.x) + int(b.radius) + 4
                ly = int(b.y) - lh // 2
                lx = min(lx, vis.shape[1] - lw - 2)
                ly = max(ly, 2)
                ly = min(ly, vis.shape[0] - lh - 2)
                if label_img.shape[2] == 4:
                    alpha = label_img[:, :, 3:4] / 255.0
                    roi = vis[ly:ly+lh, lx:lx+lw]
                    vis[ly:ly+lh, lx:lx+lw] = (alpha * label_img[:, :, :3] + (1 - alpha) * roi).astype(np.uint8)
                else:
                    vis[ly:ly+lh, lx:lx+lw] = label_img[:, :, :3]

        # 4. 击球路线已移除

        # 5. 信息叠加
        cv2.putText(vis, f"Game: {game_type}", (10, 30),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        cv2.putText(vis, f"Balls: {len(balls)}", (10, 60),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

        return vis

    @staticmethod
    def _render_chinese_text_cached(text: str, bgr_color: tuple, font_size: int = 13) -> Optional[np.ndarray]:
        """带缓存的 PIL 中文文字渲染（避免重复创建字体对象）"""
        if not hasattr(Visualizer, '_text_cache'):
            Visualizer._text_cache = {}
            Visualizer._font_cache = None

        cache_key = (text, tuple(bgr_color), font_size)
        if cache_key in Visualizer._text_cache:
            return Visualizer._text_cache[cache_key]

        result = Visualizer._render_chinese_text(text, bgr_color, font_size)
        if result is not None:
            Visualizer._text_cache[cache_key] = result
            # 限制缓存大小
            if len(Visualizer._text_cache) > 50:
                Visualizer._text_cache.clear()
        return result

    @staticmethod
    def _render_chinese_text(text: str, bgr_color: tuple, font_size: int = 13) -> Optional[np.ndarray]:
        """
        使用 PIL 渲染中文文字，返回 RGBA numpy 数组。
        自动检测系统中可用的中文字体。
        """
        # 尝试多个常见中文字体路径
        font_paths = [
            # Windows 字体
            "C:/Windows/Fonts/msyh.ttc",        # 微软雅黑
            "C:/Windows/Fonts/msyhbd.ttc",      # 微软雅黑粗体
            "C:/Windows/Fonts/simsun.ttc",      # 宋体
            "C:/Windows/Fonts/simhei.ttf",      # 黑体
            "C:/Windows/Fonts/STKAITI.TTF",     # 华文楷体
            # Linux 字体
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            # macOS 字体
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/STHeiti Light.ttc",
        ]

        font = None
        for fp in font_paths:
            if os.path.exists(fp):
                try:
                    font = ImageFont.truetype(fp, font_size)
                    break
                except Exception:
                    continue

        if font is None:
            # 回退：使用 PIL 默认字体（不支持中文，但至少不会崩溃）
            try:
                font = ImageFont.load_default()
            except Exception:
                return None

        # BGR -> RGB
        rgb_color = (bgr_color[2], bgr_color[1], bgr_color[0])

        # 计算文字尺寸
        temp_img = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
        temp_draw = ImageDraw.Draw(temp_img)
        bbox = temp_draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]

        # 创建带 padding 的透明背景图片
        pad = 4
        img = Image.new("RGBA", (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # 绘制阴影（黑色描边效果）
        shadow_color = (0, 0, 0, 200)
        for dx, dy in [(-1, -1), (-1, 1), (1, -1), (1, 1), (0, 1), (1, 0), (0, -1), (-1, 0)]:
            draw.text((pad + dx, pad + dy), text, font=font, fill=shadow_color)

        # 绘制文字主体
        draw.text((pad, pad), text, font=font, fill=(rgb_color[0], rgb_color[1], rgb_color[2], 255))

        # 转为 numpy RGBA
        return np.array(img)


# ============================================================
# 主系统
# ============================================================

class BilliardRecognitionSystem:
    """台球桌面识别主系统"""

    def __init__(self, video_path: str, output_dir: str = "output", game_type: str = "auto",
                 init_frames: int = 10, tracking_mode: bool = False, use_yolo: bool = False):
        self.video_path = video_path
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.game_type = game_type
        self.init_frames = init_frames
        self.tracking_mode = tracking_mode

        # 初始化模块
        self.table_detector = TableDetector()
        self.pocket_detector = PocketDetector()
        self.ball_detector = BallDetector(game_type=game_type,
                                          init_frames=init_frames,
                                          tracking_mode=tracking_mode,
                                          use_yolo=use_yolo)
        self.classifier = GameTypeClassifier()
        self.visualizer = Visualizer()

        # 结果存储
        self.session = None

    def process(self, process_every_n_frames: int = 1, show_preview: bool = False):
        """
        处理视频 —— 多线程架构：
        - 主线程：按视频原始帧率读取帧 → 显示预览 → 写入输出视频（绝对流畅）
        - 检测线程：异步执行完整的检测管线，结果通过线程安全队列传回
        完全解耦检测延迟与显示流畅度。
        """
        from queue import Queue

        cap = cv2.VideoCapture(self.video_path)
        if not cap.isOpened():
            raise RuntimeError(f"无法打开视频: {self.video_path}")

        # 重置母球锁定状态（新视频从头开始）
        self.ball_detector._locked_cue_position = None
        self.ball_detector._locked_cue_radius = None
        self.ball_detector._cue_lock_frames = 0
        # 重置记忆追踪状态
        self.ball_detector._memory_phase = "init"
        self.ball_detector._init_frame_idx = 0
        self.ball_detector._memory_locked = False
        self.ball_detector._ball_memory = {}
        self.ball_detector._init_votes = {}
        self.ball_detector._track_history = {}
        self.ball_detector._track_colors = {}
        self.ball_detector._track_lost_count = {}
        self.ball_detector._next_track_id = 0

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        if fps <= 0:
            fps = 30.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        duration = total_frames / fps if fps > 0 else 0
        frame_interval = 1.0 / fps

        print(f"\n{'='*60}")
        print(f"  台球桌面识别系统")
        print(f"{'='*60}")
        print(f"  视频: {Path(self.video_path).name}")
        print(f"  分辨率: {width}x{height}")
        print(f"  总帧数: {total_frames} | FPS: {fps:.2f} | 时长: {duration:.1f}s")
        print(f"  处理间隔: 每 {process_every_n_frames} 帧")
        print(f"  固定桌面: 是（首帧锁定）")
        print(f"{'='*60}\n")

        # 输出视频
        fourcc = cv2.VideoWriter_fourcc(*'avc1')
        out_video_path = str(self.output_dir / "annotated_output.mp4")
        out_writer = cv2.VideoWriter(out_video_path, fourcc, fps, (width, height))

        self.session = SessionResult(
            video_path=self.video_path,
            total_frames=total_frames,
            fps=fps,
            duration_sec=duration
        )

        game_type_votes = defaultdict(int)

        # 固定桌面/袋口
        locked_table_info: Optional[TableInfo] = None
        locked_pockets: Optional[List[Pocket]] = None

        # === 线程间共享状态（锁保护） ===
        state_lock = threading.Lock()
        shared_state = {
            "last_vis_frame": None,    # 最新检测结果的可视化帧
            "last_balls": [],
            "last_pockets": [],
            "last_table_info": None,
            "last_gt": None,
            "last_processed_frame_idx": -1,  # 最近完成检测的帧号
            "running": True,            # 主线程通知检测线程退出
        }

        # === 检测线程：从队列取帧 → 执行完整检测 → 更新共享状态 ===
        # 使用最多 1 个积压帧的队列，保证检测线程只处理最新帧
        frame_queue = Queue(maxsize=1)

        def _detection_worker():
            nonlocal locked_table_info, locked_pockets
            while shared_state["running"]:
                try:
                    item = frame_queue.get(timeout=0.5)
                except:
                    continue
                if item is None:
                    break

                det_frame, det_idx = item

                # 桌面检测（首帧后锁定）
                if locked_table_info is not None:
                    table_info = locked_table_info
                    pockets = locked_pockets
                else:
                    table_info = self.table_detector.detect(det_frame)
                    pockets = self.pocket_detector.detect(det_frame, table_info)

                # 球体检测
                table_info.pockets = pockets
                balls = self.ball_detector.detect(det_frame, table_info)

                # 玩法分类
                if self.game_type == "snooker":
                    gt = GameType.SNOOKER
                elif self.game_type == "chinese_eight":
                    gt = GameType.CHINESE_EIGHT
                else:
                    gt = self.classifier.classify(balls)

                # 可视化
                vis_frame = self.visualizer.draw(det_frame, balls, pockets, table_info, gt.value)

                # 更新共享状态
                with state_lock:
                    shared_state["last_vis_frame"] = vis_frame
                    shared_state["last_balls"] = balls
                    shared_state["last_pockets"] = pockets
                    shared_state["last_table_info"] = table_info
                    shared_state["last_gt"] = gt
                    shared_state["last_processed_frame_idx"] = det_idx

                # 保存帧结果
                timestamp = det_idx / fps if fps > 0 else 0
                frame_result = FrameResult(
                    frame_index=det_idx,
                    timestamp_sec=round(timestamp, 2),
                    game_type=gt.value,
                    table_info={
                        "corners": table_info.table_corners,
                        "center": list(table_info.table_center),
                        "width_px": round(table_info.table_width, 1),
                        "height_px": round(table_info.table_height, 1),
                        "green_area_ratio": round(table_info.green_mask_area, 3),
                    },
                    balls=[{
                        "id": b.ball_id, "x": round(b.x, 1), "y": round(b.y, 1),
                        "radius": round(b.radius, 1), "color": b.color_name,
                        "hex": b.color_hex, "type": b.ball_type, "confidence": b.confidence
                    } for b in balls],
                    pockets=[{
                        "id": p.pocket_id, "x": round(p.x, 1), "y": round(p.y, 1),
                        "radius": round(p.radius, 1), "position": p.position
                    } for p in pockets]
                )
                self.session.frames.append(frame_result)
                game_type_votes[gt.value] += 1

                # 首帧锁定桌面
                if locked_table_info is None and len(table_info.table_corners) >= 4:
                    locked_table_info = table_info
                    locked_pockets = pockets
                    print(f"  🔒 桌面已锁定（帧 #{det_idx}）")

        # 启动检测线程
        detector_thread = threading.Thread(target=_detection_worker, daemon=True)
        detector_thread.start()

        frame_idx = 0
        processed_count = 0
        next_frame_time = time.time()

        try:
            while True:
                # === 精确帧率控制 ===
                now = time.time()
                if now < next_frame_time:
                    sleep_s = next_frame_time - now
                    if show_preview:
                        key = cv2.waitKey(int(sleep_s * 1000)) & 0xFF
                        if key == ord('q'):
                            break
                    else:
                        time.sleep(sleep_s)
                next_frame_time = max(now, next_frame_time) + frame_interval

                ret, frame = cap.read()
                if not ret:
                    break

                is_process_frame = (frame_idx % process_every_n_frames == 0)

                # 如果是检测帧，把帧推给检测线程（非阻塞，丢弃积压的旧帧）
                # ★ 性能优化：cap.read() 每次返回新数组，不需要 copy
                if is_process_frame:
                    try:
                        frame_queue.put_nowait((frame, frame_idx))
                    except:
                        pass  # 队列满说明检测线程还在处理上一帧，直接跳过

                # === 获取最新检测结果用于显示/写入 ===
                with state_lock:
                    cur_vis = shared_state["last_vis_frame"]
                    cur_balls = shared_state["last_balls"]
                    cur_processed = shared_state["last_processed_frame_idx"]

                # 写入输出视频
                if cur_vis is not None:
                    out_writer.write(cur_vis)

                # === 预览显示（始终用最新检测结果） ===
                if show_preview:
                    if cur_vis is not None:
                        display_frame = cur_vis
                    else:
                        display_frame = frame
                    preview = cv2.resize(display_frame, (960, 540))
                    cv2.imshow("Billiard Recognition", preview)
                    key = cv2.waitKey(1) & 0xFF
                    if key == ord('q'):
                        break

                frame_idx += 1

                # 每 30 帧打印进度
                if cur_vis is not None and frame_idx % 30 == 0 and cur_processed > processed_count:
                    processed_count = cur_processed
                    with state_lock:
                        b = shared_state["last_balls"]
                        g = shared_state["last_gt"]
                    gt_str = g.value if g else "?"
                    print(f"  进度: {frame_idx}/{total_frames} 帧 "
                          f"({100*frame_idx/max(total_frames,1):.1f}%) | "
                          f"检测到 {len(b)} 颗球 | 玩法: {gt_str}")

        finally:
            # 通知检测线程退出
            shared_state["running"] = False
            try:
                frame_queue.put_nowait(None)
            except:
                pass
            detector_thread.join(timeout=2)

        cap.release()
        out_writer.release()
        if show_preview:
            cv2.destroyAllWindows()

        # 最终玩法判定（取多数投票）
        final_game_type = max(game_type_votes, key=game_type_votes.get) if game_type_votes else "unknown"
        self.session.game_type = final_game_type

        actual_processed = len(self.session.frames)
        print(f"\n  处理完成! 共处理 {actual_processed} 帧")
        print(f"  最终判定玩法: {final_game_type}")
        print(f"  各玩法投票: {dict(game_type_votes)}")

        # 保存 JSON
        self._save_json()
        print(f"  输出视频: {out_video_path}")
        print(f"  JSON 数据: {self.output_dir / 'recognition_result.json'}")
        print(f"{'='*60}\n")

        return self.session

    def _save_json(self):
        """保存完整 JSON 结果"""
        if not self.session:
            return

        # 完整版（所有帧）
        full_json_path = self.output_dir / "recognition_result.json"
        with open(full_json_path, "w", encoding="utf-8") as f:
            json.dump(self.session.to_dict(), f, ensure_ascii=False, indent=2)

        # 摘要版（关键信息）
        summary = {
            "video_path": self.session.video_path,
            "total_frames": self.session.total_frames,
            "fps": self.session.fps,
            "duration_sec": self.session.duration_sec,
            "game_type": self.session.game_type,
            "processed_frames": len(self.session.frames),
            "per_frame_summary": []
        }

        for fr in self.session.frames:
            summary["per_frame_summary"].append({
                "frame": fr.frame_index,
                "timestamp": fr.timestamp_sec,
                "game_type": fr.game_type,
                "ball_count": len(fr.balls),
                "ball_details": fr.balls,
                "pocket_count": len(fr.pockets),
                "pocket_details": fr.pockets,
                "table_width_px": fr.table_info.get("width_px", 0),
                "table_height_px": fr.table_info.get("height_px", 0)
            })

        summary_path = self.output_dir / "recognition_summary.json"
        with open(summary_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)

        # 单独保存球桌静态信息
        if self.session.frames:
            first = self.session.frames[0]
            table_static = {
                "game_type": self.session.game_type,
                "table_info": first.table_info,
                "pockets": first.pockets,
                "description": self._get_game_description(self.session.game_type)
            }
            static_path = self.output_dir / "table_info.json"
            with open(static_path, "w", encoding="utf-8") as f:
                json.dump(table_static, f, ensure_ascii=False, indent=2)

    @staticmethod
    def _get_game_description(game_type: str) -> str:
        if game_type == "chinese_eight":
            return "中式八球：使用1颗母球+15颗目标球(1-7号全色球, 9-15号花色球, 8号黑球)，桌面尺寸约2540×1270mm"
        elif game_type == "snooker":
            return "斯诺克：使用1颗母球+15颗红球+6颗彩球(黄绿棕蓝粉黑)，桌面尺寸约3569×1778mm"
        return "未知玩法"

    # ================================================================
    # 小程序兼容格式导出
    # ================================================================

    def _convert_to_miniprogram_format(self) -> dict:
        """
        将识别结果转换为微信小程序 billiard-sim 页面兼容的 JSON 格式
        格式版本 2.0，兼容 loadTwinJSON() 和 loadFrameJSON()
        """
        if not self.session or not self.session.frames:
            return {}

        # 球桌坐标系：统一映射到 800x400
        TARGET_W, TARGET_H = 800, 400

        # 获取源坐标系（取第一帧的桌面尺寸）
        first_frame = self.session.frames[0]
        src_w = first_frame.table_info.get("width_px", 800)
        src_h = first_frame.table_info.get("height_px", 400)
        sx = TARGET_W / max(src_w, 1)
        sy = TARGET_H / max(src_h, 1)

        game_type_map = {
            "chinese_eight": "chinese8",
            "snooker": "snooker",
            "unknown": "chinese8"
        }
        mapped_game_type = game_type_map.get(self.session.game_type, "chinese8")

        # 中式八球颜色配置
        CHINESE8_COLORS = {
            0:  "#ffffff", 1:  "#f1c40f", 2:  "#3498db", 3:  "#e74c3c",
            4:  "#9b59b6", 5:  "#e67e22", 6:  "#27ae60", 7:  "#c0392b",
            8:  "#1a1a1a", 9:  "#f1c40f", 10: "#3498db", 11: "#e74c3c",
            12: "#9b59b6", 13: "#e67e22", 14: "#27ae60", 15: "#c0392b"
        }

        SNOOKER_COLORS = {
            "cue": "#ffffff", "red": "#e74c3c", "yellow": "#f1c40f",
            "green": "#27ae60", "brown": "#8b4513", "blue": "#3498db",
            "pink": "#ff69b4", "black": "#1a1a1a"
        }

        def get_color(ball_info, ball_id, game_type):
            """根据球类型映射颜色"""
            bt = ball_info.get("type", "")
            if game_type == "snooker":
                if bt == "cue":
                    return "#ffffff"
                elif bt == "red":
                    return "#e74c3c"
                else:
                    color_name = ball_info.get("color", "").lower()
                    for key, hex_color in SNOOKER_COLORS.items():
                        if key in color_name:
                            return hex_color
                    return "#cccccc"
            else:
                # 中式八球：根据 id 映射颜色
                bid = ball_id % 16
                return CHINESE8_COLORS.get(bid, "#888888")

        def get_number(ball_info, ball_id, game_type):
            """获取球号"""
            if game_type == "snooker":
                bt = ball_info.get("type", "")
                if bt == "cue":
                    return 0
                elif bt == "red":
                    return -1  # 红球不显示号码
                else:
                    return ball_id  # 彩球显示 id
            else:
                return ball_id % 16

        # 构建帧数据
        frames = []
        for fr in self.session.frames:
            frame_balls = []
            for i, b in enumerate(fr.balls):
                bid = b.get("id", i)
                frame_balls.append({
                    "id": bid,
                    "x": round(b.get("x", 0) * sx, 1),
                    "y": round(b.get("y", 0) * sy, 1),
                    "color": get_color(b, bid, mapped_game_type),
                    "number": get_number(b, bid, mapped_game_type),
                    "pocketed": False
                })
            frames.append({
                "frame": fr.frame_index,
                "time": fr.timestamp_sec,
                "balls": frame_balls
            })

        # 袋口数据
        pockets = []
        if self.session.frames and self.session.frames[0].pockets:
            for p in self.session.frames[0].pockets:
                pockets.append({
                    "x": round(p.get("x", 0) * sx, 1),
                    "y": round(p.get("y", 0) * sy, 1)
                })

        result = {
            "version": "2.0",
            "gameType": mapped_game_type,
            "name": f"{'斯诺克' if mapped_game_type == 'snooker' else '中式八球'} 识别回放",
            "fps": self.session.fps or 20,
            "table": {
                "width": TARGET_W,
                "height": TARGET_H,
                "pockets": pockets
            },
            "players": [
                {"name": "选手A", "score": 0},
                {"name": "选手B", "score": 0}
            ],
            "match": {
                "gameType": mapped_game_type,
                "fps": self.session.fps or 20,
                "totalFrames": len(frames)
            },
            "frames": frames,
            "shots": [],  # 击球记录（可后续扩展）
            "stats": {
                "totalShots": 0,
                "totalFrames": len(frames),
                "duration": self.session.duration_sec
            }
        }

        return result

    def export_miniprogram_json(self, output_path: Optional[str] = None) -> str:
        """
        导出小程序兼容的 JSON 文件
        返回文件路径
        """
        if output_path is None:
            output_path = str(self.output_dir / "miniprogram_data.json")

        data = self._convert_to_miniprogram_format()
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        print(f"  小程序兼容数据已导出: {output_path}")
        return output_path

    # ================================================================
    # WebSocket 实时推送到 Node.js 中继服务器 (server.js:8081)
    # ================================================================

    def stream_to_server(self, server_host: str = "127.0.0.1",
                         server_port: int = 8081,
                         process_every_n_frames: int = 1,
                         show_preview: bool = False,
                         max_fps: float = 30):
        """
        多线程架构实时推送：
        - 主线程：按视频原始帧率读取帧 → 推给检测队列 → WebSocket 发送最新检测结果 → 显示预览
        - 检测线程：异步执行完整检测管线（桌面+袋口+球+可视化+base64编码）
        完全解耦检测延迟与推送/显示流畅度。
        """
        from queue import Queue

        print(f"\n{'='*60}")
        print(f"  台球实时识别 → 浏览器监控面板推送模式")
        print(f"  目标服务器: ws://{server_host}:{server_port}")
        print(f"  处理间隔: 每 {process_every_n_frames} 帧")
        print(f"  架构: 多线程（检测异步，主线程流畅推送）")
        print(f"{'='*60}\n")

        # 连接到 Node.js 服务器
        ws_sock = None
        try:
            ws_sock = self._connect_websocket(server_host, server_port)
            if ws_sock is None:
                print("  [错误] 无法连接到服务器，请确保 server.js 已启动")
                print(f"         启动命令: node server.js")
                return None
            print(f"  [连接] 已连接到 ws://{server_host}:{server_port}")
        except Exception as e:
            print(f"  [错误] 连接服务器失败: {e}")
            return None

        cap = cv2.VideoCapture(self.video_path)
        if not cap.isOpened():
            raise RuntimeError(f"无法打开视频: {self.video_path}")

        # 重置状态
        self.ball_detector._locked_cue_position = None
        self.ball_detector._locked_cue_radius = None
        self.ball_detector._cue_lock_frames = 0
        self.ball_detector._memory_phase = "init"
        self.ball_detector._init_frame_idx = 0
        self.ball_detector._memory_locked = False
        self.ball_detector._ball_memory = {}
        self.ball_detector._init_votes = {}
        self.ball_detector._track_history = {}
        self.ball_detector._track_colors = {}
        self.ball_detector._track_lost_count = {}
        self.ball_detector._next_track_id = 0

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        if fps <= 0:
            fps = 30.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        frame_interval = 1.0 / fps

        print(f"  视频: {Path(self.video_path).name}")
        print(f"  分辨率: {width}x{height} | FPS: {fps:.2f}")
        print(f"  总帧数: {total_frames}")
        if self.tracking_mode:
            print(f"  🔵 记忆追踪: 前 {self.init_frames} 帧初始化，后续纯追踪")
        print(f"  按 'q' 退出预览, 按 'Ctrl+C' 停止推送\n")

        # === 线程间共享状态（锁保护） ===
        state_lock = threading.Lock()
        shared_state = {
            "frame_data": None,          # 最新检测结果（含 balls/pockets/tableInfo 等字段）
            "vis_frame": None,           # 最新全量标注帧（用于本地预览）
            "pushed_count": 0,           # 已推送计数
            "last_pushed_id": None,      # 最近推送的帧号
            "running": True,
        }

        # === 发送队列（解耦 WebSocket 发送） ===
        # 检测线程产出 JSON → send_queue → 发送线程异步发送
        # maxsize=5：缓冲足够帧数
        send_queue = Queue(maxsize=5)

        # 固定桌面/袋口
        locked_table_info: Optional[TableInfo] = None
        locked_pockets: Optional[List[Pocket]] = None

        # === 检测线程 ===
        # 使用最多 1 个积压帧的队列，保证检测线程只处理最新帧
        frame_queue = Queue(maxsize=1)

        def _detection_worker():
            nonlocal locked_table_info, locked_pockets
            while shared_state["running"]:
                try:
                    item = frame_queue.get(timeout=0.5)
                except:
                    continue
                if item is None:
                    break

                det_frame, det_idx = item

                # 桌面检测（首帧后锁定）
                if locked_table_info is not None:
                    table_info = locked_table_info
                    pockets = locked_pockets
                else:
                    table_info = self.table_detector.detect(det_frame)
                    pockets = self.pocket_detector.detect(det_frame, table_info)

                # 球体检测
                table_info.pockets = pockets
                balls = self.ball_detector.detect(det_frame, table_info)

                # 玩法分类
                if self.game_type == "snooker":
                    gt = GameType.SNOOKER
                elif self.game_type == "chinese_eight":
                    gt = GameType.CHINESE_EIGHT
                else:
                    gt = self.classifier.classify(balls)

                # 可视化 + JPEG编码 + Base64
                # ★ 性能优化：降低 JPEG 质量 90→75，发送队列满时跳过编码/序列化
                timestamp = det_idx / fps if fps > 0 else 0
                vis_frame = self.visualizer.draw(det_frame, balls, pockets, table_info, gt.value)
                # 编码预览帧
                preview_h = 1080
                preview_w = int(vis_frame.shape[1] * preview_h / vis_frame.shape[0])
                vis_preview = cv2.resize(vis_frame, (preview_w, preview_h))
                _, vis_buffer = cv2.imencode('.jpg', vis_preview, [cv2.IMWRITE_JPEG_QUALITY, 90])
                vis_base64 = base64.b64encode(vis_buffer).decode('utf-8')

                # 构建帧数据
                frame_data = {
                    "type": "frame",
                    "frameNumber": det_idx,
                    "timestamp": round(timestamp, 2),
                    "gameType": gt.value,
                    "originalImage": vis_base64,
                    "processedImage": vis_base64,
                    "videoWidth": vis_preview.shape[1],
                    "videoHeight": vis_preview.shape[0],
                    "balls": [{
                        "id": b.ball_id, "x": round(b.x, 1), "y": round(b.y, 1),
                        "radius": round(b.radius, 1), "color": b.color_hex,
                        "colorName": b.color_name, "ballType": b.ball_type,
                        "confidence": b.confidence, "pocketed": False
                    } for b in balls],
                    "pockets": [{
                        "id": p.pocket_id, "x": round(p.x, 1), "y": round(p.y, 1),
                        "radius": round(p.radius, 1), "position": p.position
                    } for p in pockets],
                    "tableInfo": {
                        "corners": table_info.table_corners,
                        "center": list(table_info.table_center),
                        "width": round(table_info.table_width, 1),
                        "height": round(table_info.table_height, 1)
                    },
                    "engineState": "running",
                    "serverTimestamp": int(time.time() * 1000)
                }

                # 更新共享状态（主线程从这里读取数据进行预览显示）
                with state_lock:
                    shared_state["frame_data"] = frame_data
                    shared_state["vis_frame"] = vis_frame
                    shared_state["pushed_count"] = shared_state["pushed_count"] + 1
                    shared_state["last_pushed_id"] = det_idx

                # 序列化 JSON 并推入发送队列（队列满时跳过）
                try:
                    if send_queue.qsize() >= 4:
                        pass  # 队列近满，跳过序列化
                    else:
                        json_str = json.dumps(frame_data, ensure_ascii=False,
                                              default=_numpy_json_default)
                        if shared_state["pushed_count"] <= 3:
                            print(f"  [调试] 帧 #{det_idx} JSON: {len(json_str.encode('utf-8'))} 字节")
                        send_queue.put_nowait(json_str)
                except:
                    pass  # 队列满 → 发送线程繁忙，丢弃



                # 首帧锁定桌面
                if locked_table_info is None and len(table_info.table_corners) >= 4:
                    locked_table_info = table_info
                    locked_pockets = pockets
                    print(f"  🔒 桌面已锁定（帧 #{det_idx}）")

        # 启动检测线程
        detector_thread = threading.Thread(target=_detection_worker, daemon=True)
        detector_thread.start()

        # === 独立发送线程（WebSocket 发送不阻塞主线程序帧率） ===
        def _send_worker():
            while shared_state["running"]:
                try:
                    json_str = send_queue.get(timeout=0.5)
                except:
                    continue
                if json_str is None:
                    break
                try:
                    self._send_ws_frame(ws_sock, json_str)
                except Exception as e:
                    print(f"  [发送失败]: {e}")
                    shared_state["running"] = False
                    break

        sender_thread = threading.Thread(target=_send_worker, daemon=True)
        sender_thread.start()

        frame_idx = 0

        # 精确帧率控制
        next_frame_time = time.time()

        try:
            while True:
                # === 精确帧率控制 ===
                now = time.time()
                if now < next_frame_time:
                    sleep_s = next_frame_time - now
                    if show_preview:
                        key = cv2.waitKey(int(sleep_s * 1000)) & 0xFF
                        if key == ord('q'):
                            break
                    else:
                        time.sleep(sleep_s)
                next_frame_time = max(now, next_frame_time) + frame_interval

                ret, frame = cap.read()
                if not ret:
                    break

                is_process_frame = (frame_idx % process_every_n_frames == 0)

                # 如果是检测帧，把帧推给检测线程（非阻塞，丢弃积压的旧帧）
                # ★ 性能优化：cap.read() 每次返回新数组，不需要 copy
                if is_process_frame:
                    try:
                        frame_queue.put_nowait((frame, frame_idx))
                    except:
                        pass  # 队列满说明检测线程还在处理上一帧，直接跳过

                # === 获取最新检测结果（用于预览和进度显示） ===
                with state_lock:
                    latest_data = shared_state["frame_data"]
                    cur_vis = shared_state["vis_frame"]
                    cur_pushed = shared_state["pushed_count"]
                    cur_last_id = shared_state["last_pushed_id"]

                # 每 30 次推送打印进度
                if cur_pushed > 0 and cur_pushed % 30 == 0 and cur_last_id is not None:
                    with state_lock:
                        b = shared_state["frame_data"]
                    ball_count = len(b.get("balls", [])) if b else 0
                    gt_val = b.get("gameType", "?") if b else "?"
                    print(f"  已推送: {cur_pushed} 帧 | 当前帧: #{frame_idx} | "
                          f"检测到 {ball_count} 颗球 | 玩法: {gt_val}")

                # === 本地预览（始终用最新检测结果） ===
                if show_preview:
                    if cur_vis is not None:
                        display_frame = cur_vis
                    else:
                        display_frame = frame
                    preview = cv2.resize(display_frame, (960, 540))
                    cv2.imshow("Billiard Live Stream", preview)
                    key = cv2.waitKey(1) & 0xFF
                    if key == ord('q'):
                        break

                frame_idx += 1

        except KeyboardInterrupt:
            print("\n  [中断] 用户停止推送")
        finally:
            # 通知检测线程和发送线程退出
            shared_state["running"] = False
            try:
                frame_queue.put_nowait(None)  # 停止检测线程
            except:
                pass
            try:
                send_queue.put_nowait(None)   # 停止发送线程
            except:
                pass
            detector_thread.join(timeout=2)
            sender_thread.join(timeout=2)

            cap.release()
            if show_preview:
                cv2.destroyAllWindows()
            if ws_sock:
                try:
                    ws_sock.close()
                except:
                    pass

        with state_lock:
            final_pushed = shared_state["pushed_count"]
        print(f"\n  推送完成! 共推送 {final_pushed} 帧")
        print(f"{'='*60}\n")
        return final_pushed

    @staticmethod
    def _connect_websocket(host: str, port: int) -> Optional[socket.socket]:
        """
        使用原始 TCP 建立 WebSocket 连接到 server.js
        发送 HTTP Upgrade 请求完成握手
        """
        import base64
        import secrets

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(10)
        try:
            sock.connect((host, port))
        except Exception:
            return None

        # 生成 WebSocket 握手 key
        ws_key = base64.b64encode(secrets.token_bytes(16)).decode()

        # 发送 HTTP Upgrade 请求（模拟 BCVE 引擎）
        handshake = (
            f"GET /billiard-vision HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n"
            f"X-Client-Type: BCVE\r\n"
            f"\r\n"
        )

        sock.sendall(handshake.encode())

        # 读取握手响应
        response = b""
        sock.settimeout(5)
        try:
            while b"\r\n\r\n" not in response:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                response += chunk
        except socket.timeout:
            pass

        if b"101" not in response:
            print(f"  [握手失败] 服务器响应: {response[:200]}")
            sock.close()
            return None

        sock.settimeout(30)
        return sock

    @staticmethod
    def _send_ws_frame(sock: socket.socket, text: str):
        """
        发送 WebSocket 文本帧
        格式: [FIN(1) + RSV(3) + Opcode(4)] [MASK(1) + PayloadLen(7)] [MaskKey(4)] [Payload]
        """
        import struct

        payload = text.encode('utf-8')
        payload_len = len(payload)

        # 帧头
        frame = bytearray()
        frame.append(0x81)  # FIN + Text opcode

        # 带 mask 的长度
        if payload_len < 126:
            frame.append(0x80 | payload_len)
        elif payload_len < 65536:
            frame.append(0x80 | 126)
            frame.extend(struct.pack(">H", payload_len))
        else:
            frame.append(0x80 | 127)
            frame.extend(struct.pack(">Q", payload_len))

        # Mask key (4 字节随机)
        mask_key = os.urandom(4)
        frame.extend(mask_key)

        # Masked payload
        masked = bytearray(payload_len)
        for i in range(payload_len):
            masked[i] = payload[i] ^ mask_key[i % 4]
        frame.extend(masked)

        sock.sendall(bytes(frame))


# ============================================================
# 命令行入口
# ============================================================

def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="台球桌面识别系统 —— 支持离线处理 + 实时推送到微信小程序",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  # 离线处理视频
  python billiard_system.py video.mp4 -o output -n 5 -p

  # 实时推送到微信小程序（需先启动 server.js）
  python billiard_system.py video.mp4 --stream

  # 导出小程序兼容 JSON 文件
  python billiard_system.py video.mp4 --miniprogram output/mp_data.json

  # 组合使用：处理 + 导出小程序格式
  python billiard_system.py video.mp4 -o output --miniprogram
        """
    )
    parser.add_argument("video", help="输入视频文件路径")
    parser.add_argument("-o", "--output", default="output", help="输出目录 (默认: output)")
    parser.add_argument("-n", "--every", type=int, default=1,
                       help="每N帧处理一次 (默认: 1，每帧都处理)")
    parser.add_argument("-p", "--preview", action="store_true",
                       help="实时显示预览窗口")
    parser.add_argument("--save-frames", action="store_true",
                       help="额外保存每帧标注图片")

    # === 新增：小程序相关参数 ===
    parser.add_argument("--stream", action="store_true",
                       help="实时推送到微信小程序（通过 server.js:8081）")
    parser.add_argument("--server-host", default="127.0.0.1",
                       help="Node.js 服务器地址 (默认: 127.0.0.1)")
    parser.add_argument("--server-port", type=int, default=8081,
                       help="Node.js 服务器端口 (默认: 8081)")
    parser.add_argument("--max-fps", type=float, default=30,
                       help="实时推送最大帧率 (默认: 30)")
    parser.add_argument("--miniprogram", nargs="?", const="",
                       help="导出小程序兼容 JSON 文件 (可选指定路径)")
    parser.add_argument("--game-type", default="auto", choices=["auto", "snooker", "chinese_eight"],
                       help="游戏类型: auto=自动检测, snooker=斯诺克, chinese_eight=中式八球 (默认: auto)")

    args = parser.parse_args()

    if not os.path.exists(args.video):
        print(f"错误: 视频文件不存在: {args.video}")
        sys.exit(1)

    system = BilliardRecognitionSystem(args.video, output_dir=args.output, game_type=args.game_type)

    # === 模式1：实时推送到微信小程序 ===
    if args.stream:
        system.stream_to_server(
            server_host=args.server_host,
            server_port=args.server_port,
            process_every_n_frames=args.every,
            show_preview=args.preview,
            max_fps=args.max_fps
        )
        return

    # === 模式2：离线处理 ===
    session = system.process(
        process_every_n_frames=args.every,
        show_preview=args.preview
    )

    # === 导出小程序兼容 JSON ===
    if args.miniprogram is not None:
        mp_path = args.miniprogram if args.miniprogram else None
        system.export_miniprogram_json(output_path=mp_path)

    # 可选：保存每帧截图
    if args.save_frames and session:
        frames_dir = Path(args.output) / "frames"
        frames_dir.mkdir(exist_ok=True)
        cap = cv2.VideoCapture(args.video)
        for fr in session.frames:
            cap.set(cv2.CAP_PROP_POS_FRAMES, fr.frame_index)
            ret, frame = cap.read()
            if ret:
                cv2.imwrite(str(frames_dir / f"frame_{fr.frame_index:06d}.jpg"), frame)
        cap.release()
        print(f"  帧截图已保存到: {frames_dir}")


if __name__ == "__main__":
    main()
