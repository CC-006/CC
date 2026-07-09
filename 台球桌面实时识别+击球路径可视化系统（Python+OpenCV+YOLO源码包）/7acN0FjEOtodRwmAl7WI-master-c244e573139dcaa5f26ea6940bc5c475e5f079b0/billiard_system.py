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
    COLOR_RANGES = [
        # 白球：高亮度 + 低饱和度（收紧条件，避免花色球白色面朝上误判）
        (np.array([0, 0, 200]), np.array([180, 40, 255]), "白球(母球)", "#FFFFFF", "cue"),
        # 黑球：低亮度
        (np.array([0, 0, 0]), np.array([180, 255, 55]), "黑球", "#101010", "black"),
        # 红色（包含两端，降低饱和度阈值以捕捉暗光红球和半红色球边缘）
        (np.array([0, 60, 50]), np.array([12, 255, 255]), "红球", "#D03030", "red"),
        (np.array([168, 60, 50]), np.array([180, 255, 255]), "红球", "#D03030", "red"),
        # 粉色（独立出来，H: 155-175，降低 S 阈值）
        (np.array([150, 45, 55]), np.array([178, 255, 255]), "粉球", "#E080B0", "solid"),
        # 黄色
        (np.array([18, 80, 55]), np.array([36, 255, 255]), "黄球", "#E0D030", "solid"),
        # 绿色（H 40-88，覆盖深绿到亮绿，V 上限放宽）
        (np.array([40, 45, 40]), np.array([88, 255, 255]), "绿球", "#308030", "solid"),
        # 蓝色
        (np.array([88, 60, 45]), np.array([132, 255, 220]), "蓝球", "#3030C0", "solid"),
        # 紫色（缩小范围，避免和粉色重叠）
        (np.array([132, 60, 50]), np.array([152, 255, 230]), "紫球", "#8030A0", "solid"),
        # 橙色/棕色
        (np.array([10, 70, 55]), np.array([20, 255, 230]), "橙球", "#E08030", "solid"),
    ]

    # 肤色 HSV 范围（用于排除球员手部/身体误检）
    # 肤色特征：H: 0-28, S: 30-210, V: 45-235
    SKIN_LOWER = np.array([0, 30, 45])
    SKIN_UPPER = np.array([28, 210, 235])

    def __init__(self, game_type: str = "auto", use_yolo: bool = False):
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

    @staticmethod
    def _preprocess_frame(frame: np.ndarray) -> np.ndarray:
        """
        光照自适应预处理：
        1. 轻量 CLAHE 自适应直方图均衡化（提升暗光区域对比度，避免过度放大噪声）
        2. 轻微高斯去噪（减少台呢纹理干扰）
        返回增强后的 BGR 帧
        """
        # 转到 LAB 色彩空间（L 通道独立于颜色）
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        l_channel, a_channel, b_channel = cv2.split(lab)

        # CLAHE：降低 clipLimit 和增大 tileGridSize 避免过度增强噪声
        clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(16, 16))
        l_channel = clahe.apply(l_channel)

        # 合并并转回 BGR
        lab = cv2.merge([l_channel, a_channel, b_channel])
        enhanced = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)

        # 轻度高斯模糊去噪（比双边滤波快 10x+）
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
        注意：HoughCircles 容易产生假阳性，需要严格参数 + 后过滤。
        """
        # 在桌面掩码内检测
        masked_gray = cv2.bitwise_and(gray, gray, mask=table_mask)

        # 更强的模糊减少噪声（防止纹理被误检为圆）
        blurred = cv2.GaussianBlur(masked_gray, (9, 9), 2.0)

        circles = cv2.HoughCircles(
            blurred, cv2.HOUGH_GRADIENT,
            dp=1.2, minDist=min_r * 4,     # 加大最小间距，大假圆更少重叠
            param1=70, param2=28,           # 进一步提高阈值，排除桌布纹理假圆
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

    def _is_near_pocket(self, cx: float, cy: float, radius: float,
                         pockets: List[Pocket], margin_ratio: float = 2.5) -> bool:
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

        # 肤色掩码
        skin_mask = (
            (inner_pixels[:, 0] >= self.SKIN_LOWER[0]) & (inner_pixels[:, 0] <= self.SKIN_UPPER[0]) &
            (inner_pixels[:, 1] >= self.SKIN_LOWER[1]) & (inner_pixels[:, 1] <= self.SKIN_UPPER[1]) &
            (inner_pixels[:, 2] >= self.SKIN_LOWER[2]) & (inner_pixels[:, 2] <= self.SKIN_UPPER[2])
        )
        skin_ratio = np.mean(skin_mask)

        # 肤色像素占比 > 40% → 人体部位
        return skin_ratio > 0.40

    def detect(self, frame: np.ndarray, table_info: TableInfo) -> List[Ball]:
        """检测所有球：光照预处理 → 动态阈值调整 → HSV 分割 → HoughCircles 补充 → 去重 → 袋口过滤"""
        # === 光照自适应预处理 ===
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

        # === HoughCircles 辅助检测（补充 HSV 分割漏检的球） ===
        hough_circles = self._hough_circle_detect(gray, table_mask, self.min_radius, self.max_radius)

        for lower, upper, color_name, color_hex, ball_type in self.COLOR_RANGES:
            # 动态调整阈值
            adj_lower, adj_upper = self._get_adjusted_range(lower, upper)

            # 创建该颜色的掩码
            color_mask = cv2.inRange(hsv, adj_lower, adj_upper)
            # 限制在桌面内
            color_mask = cv2.bitwise_and(color_mask, color_mask, mask=table_mask)

            # 形态学处理：开运算去噪 + 闭运算填充孔洞
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
            color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_OPEN, kernel, iterations=1)
            color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_CLOSE, kernel, iterations=2)

            contours, _ = cv2.findContours(color_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            for cnt in contours:
                area = cv2.contourArea(cnt)
                if area < self.min_area:
                    continue

                (x, y), radius = cv2.minEnclosingCircle(cnt)
                radius = int(radius)
                if radius < self.min_radius or radius > self.max_radius:
                    continue

                # === 袋口过滤：跳过距离袋口太近的候选 ===
                if pockets and self._is_near_pocket(float(x), float(y), float(radius), pockets):
                    continue

                # 圆形度检查（收紧：桌布纹理不可能高圆形度）
                perimeter = cv2.arcLength(cnt, True) + 1e-6
                circularity = 4 * np.pi * area / (perimeter * perimeter)
                if circularity < 0.55:  # 从 0.40 收紧到 0.55，排除不规则纹理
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
            # 袋口过滤
            if pockets and self._is_near_pocket(float(hx), float(hy), float(hr), pockets):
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
                        real_type = "solid"
                    b.ball_type = real_type
                    b.color_name = self._type_to_name(real_type)
                    b.color_hex = self._type_to_hex(real_type)

        # --- 红球数量约束 ---
        all_balls = self._limit_red_balls(enhanced, all_balls)

        # --- 低置信度球标注为"待识别" ---
        all_balls = self._mark_uncertain_balls(enhanced, all_balls)

        # === 时序跟踪：用历史轨迹稳定当前帧的检测结果 ===
        all_balls = self._temporal_tracking(all_balls)

        return all_balls

    def _temporal_tracking(self, current_balls: List[Ball]) -> List[Ball]:
        """
        时序跟踪器：
        1. 将当前帧的球与历史轨迹匹配
        2. 对匹配的球，用历史颜色修正当前颜色（减少闪烁）
        3. 对丢失的球，保留短暂时间（抗漏检）
        """
        if not current_balls:
            # 所有轨迹丢失计数+1，超限则删除
            for tid in list(self._track_history.keys()):
                self._track_lost_count[tid] = self._track_lost_count.get(tid, 0) + 1
                if self._track_lost_count[tid] > self._track_max_age:
                    del self._track_history[tid]
                    self._track_colors.pop(tid, None)
                    self._track_lost_count.pop(tid, None)
            return current_balls

        # 当前球位置列表
        curr_positions = [(b.x, b.y) for b in current_balls]
        curr_colors = [(b.color_name, b.color_hex, b.ball_type, b.confidence) for b in current_balls]

        # 如果历史为空，初始化
        if not self._track_history:
            for i, b in enumerate(current_balls):
                tid = self._next_track_id
                self._next_track_id += 1
                self._track_history[tid] = [(b.x, b.y)]
                self._track_colors[tid] = (b.color_name, b.color_hex, b.ball_type, b.confidence)
                b.ball_id = tid
            return current_balls

        # 匈牙利匹配（贪心最近邻）
        matched_pairs = []
        used_curr = set()
        used_hist = set()

        # 所有 (历史id, 最后已知位置) 对
        hist_items = []
        for tid, history in self._track_history.items():
            if history:
                last_pos = history[-1]
                # 必须是一个数值元组，不能是 "lost" 标记
                if (isinstance(last_pos, tuple) and len(last_pos) == 2
                        and isinstance(last_pos[0], (int, float, np.floating))
                        and isinstance(last_pos[1], (int, float, np.floating))):
                    hist_items.append((tid, last_pos))

        if hist_items:
            # 计算距离矩阵
            for ci, (cx, cy) in enumerate(curr_positions):
                for ti, (tid, (hx, hy)) in enumerate(hist_items):
                    dist = np.sqrt((cx - hx)**2 + (cy - hy)**2)
                    matched_pairs.append((dist, ci, tid))

            matched_pairs.sort(key=lambda x: x[0])

            for dist, ci, tid in matched_pairs:
                if ci in used_curr or tid in used_hist:
                    continue
                max_move = 60  # 最大允许帧间移动距离
                if dist < max_move:
                    used_curr.add(ci)
                    used_hist.add(tid)
                    # 更新轨迹
                    self._track_history[tid].append((curr_positions[ci][0], curr_positions[ci][1]))
                    if len(self._track_history[tid]) > 30:
                        self._track_history[tid].pop(0)

                    # === 关键：用历史颜色修正当前颜色 ===
                    hist_color = self._track_colors.get(tid)
                    if hist_color:
                        hist_name, hist_hex, hist_type, hist_conf = hist_color
                        curr_name, curr_hex, curr_type, curr_conf = curr_colors[ci]
                        # 如果历史置信度高且当前是"待识别"，用历史结果覆盖
                        if hist_conf > 0.5 and (curr_conf < 0.35 or curr_name == "待识别"):
                            current_balls[ci].color_name = hist_name
                            current_balls[ci].color_hex = hist_hex
                            current_balls[ci].ball_type = hist_type
                            current_balls[ci].confidence = hist_conf * 0.85  # 略微降低置信度
                        # 如果当前置信度足够高，更新历史
                        elif curr_conf >= 0.35 and curr_name != "待识别":
                            self._track_colors[tid] = curr_colors[ci]
                    else:
                        self._track_colors[tid] = curr_colors[ci]

                    current_balls[ci].ball_id = tid

        # 未匹配的当前球：新建轨迹
        for ci in range(len(current_balls)):
            if ci not in used_curr:
                tid = self._next_track_id
                self._next_track_id += 1
                self._track_history[tid] = [(curr_positions[ci][0], curr_positions[ci][1])]
                self._track_colors[tid] = curr_colors[ci]
                current_balls[ci].ball_id = tid

        # 清理过期轨迹
        for tid in list(self._track_history.keys()):
            if tid not in used_hist:
                self._track_lost_count[tid] = self._track_lost_count.get(tid, 0) + 1
                if self._track_lost_count[tid] > self._track_max_age:
                    del self._track_history[tid]
                    self._track_colors.pop(tid, None)
                    self._track_lost_count.pop(tid, None)
            else:
                # 已匹配，重置丢失计数
                self._track_lost_count[tid] = 0

        return current_balls

    def _fix_false_cue_balls(self, frame: np.ndarray, balls: List[Ball]) -> List[Ball]:
        """
        当检测到多个 cue（母球）时，将多余的"母球"修正为其实际颜色。
        花色球白色面朝上时可能被误判为母球。
        
        优先级：
        1. 有红点的球 > 无红点的球（母球特征）
        2. 靠近上一帧母球位置的 > 远离的（跨帧追踪）
        3. 边缘颜色判断（边缘有色 → 花色球）
        """
        cue_balls = [(i, b) for i, b in enumerate(balls) if b.ball_type == "cue"]
        if len(cue_balls) <= 1:
            # 只有1个母球候选时，更新锁定位置
            if len(cue_balls) == 1:
                _, cb = cue_balls[0]
                self._locked_cue_position = (cb.x, cb.y)
                self._locked_cue_radius = cb.radius
                self._cue_lock_frames = min(self._cue_lock_frames + 1, 300)  # 上限防溢出
            else:
                # 本帧没检测到母球，递减锁定帧数
                self._cue_lock_frames = max(self._cue_lock_frames - 1, 0)
                if self._cue_lock_frames <= 0:
                    self._locked_cue_position = None
                    self._locked_cue_radius = None
            return balls

        # 多个母球候选 → 需要甄别真正的母球
        # 1. 检查红点特征
        for i, b in cue_balls:
            if self._has_cue_red_dots(frame, int(b.x), int(b.y), int(b.radius)):
                # 发现红点 → 这是真正的母球，标记其他候选为假母球
                for j, other in cue_balls:
                    if j != i:
                        real_type = self._detect_true_color_from_ring(frame, int(other.x), int(other.y), int(other.radius))
                        if real_type is None or real_type == "cue":
                            real_type = "solid"  # 默认修正为花色球
                        other.ball_type = real_type
                        other.color_name = self._type_to_name(real_type)
                        other.color_hex = self._type_to_hex(real_type)
                # 更新锁定
                self._locked_cue_position = (b.x, b.y)
                self._locked_cue_radius = b.radius
                self._cue_lock_frames = 1
                return balls

        # 2. 检查跨帧锁定：优先保留靠近上一帧母球位置的候选
        if self._locked_cue_position is not None and self._cue_lock_frames > 0:
            lx, ly = self._locked_cue_position
            # 找距离上一帧锁定位置最近的候选
            best_idx, best_b, best_dist = None, None, float("inf")
            for i, b in cue_balls:
                dist = np.sqrt((b.x - lx)**2 + (b.y - ly)**2)
                if dist < best_dist:
                    best_dist = dist
                    best_idx = i
                    best_b = b
            # 如果最近的距离在合理范围内（母球不可能瞬移太远），保留它
            max_move = self._locked_cue_radius * 3 if self._locked_cue_radius else 50
            if best_dist < max_move and best_b is not None:
                for j, other in cue_balls:
                    if j != best_idx:
                        real_type = self._detect_true_color_from_ring(frame, int(other.x), int(other.y), int(other.radius))
                        if real_type is None or real_type == "cue":
                            real_type = "solid"
                        other.ball_type = real_type
                        other.color_name = self._type_to_name(real_type)
                        other.color_hex = self._type_to_hex(real_type)
                self._locked_cue_position = (best_b.x, best_b.y)
                self._locked_cue_radius = best_b.radius
                self._cue_lock_frames = min(self._cue_lock_frames + 1, 300)
                return balls

        # 3. 回退：对每个被标为 cue 的球，采样其整个圆形区域判断真实颜色
        for i, b in cue_balls:
            real_type = self._detect_true_color_from_ring(frame, int(b.x), int(b.y), int(b.radius))
            if real_type is not None and real_type != "cue":
                b.ball_type = real_type
                b.color_name = self._type_to_name(real_type)
                b.color_hex = self._type_to_hex(real_type)

        # 修正后重新统计母球数量
        remaining_cue = [b for b in balls if b.ball_type == "cue"]
        if len(remaining_cue) == 1:
            self._locked_cue_position = (remaining_cue[0].x, remaining_cue[0].y)
            self._locked_cue_radius = remaining_cue[0].radius
            self._cue_lock_frames = min(self._cue_lock_frames + 1, 300)
        elif len(remaining_cue) > 1:
            # 仍然多个：保留第一个，其余全部修正
            for b in remaining_cue[1:]:
                b.ball_type = "solid"
                b.color_name = self._type_to_name("solid")
                b.color_hex = self._type_to_hex("solid")
            self._locked_cue_position = (remaining_cue[0].x, remaining_cue[0].y)
            self._locked_cue_radius = remaining_cue[0].radius
            self._cue_lock_frames = 1
        else:
            # 全部被修正为非母球，递减锁定
            self._cue_lock_frames = max(self._cue_lock_frames - 1, 0)
            if self._cue_lock_frames <= 0:
                self._locked_cue_position = None
                self._locked_cue_radius = None

        return balls

    def _detect_true_color_from_ring(self, frame: np.ndarray, cx: int, cy: int, radius: int) -> Optional[str]:
        """
        从球的环形边缘区域检测真实颜色。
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

        # 取外圈环形（半径 60%~100%）的像素
        edge_mask = (dist > r * 0.55) & (dist <= r)
        edge_pixels = roi_hsv[edge_mask]
        if len(edge_pixels) < 10:
            return None

        edge_h = np.median(edge_pixels[:, 0])
        edge_s = np.median(edge_pixels[:, 1])
        edge_v = np.median(edge_pixels[:, 2])

        # 边缘有色素的比例
        colored_ratio = np.mean(edge_pixels[:, 1] > 50)

        if colored_ratio < 0.10:
            return None  # 边缘也白，可能是真母球

        # 按色相判断颜色类型（放宽阈值以覆盖暗光和半色球边缘）
        if edge_h <= 12 or edge_h >= 168:
            # 红色相：需要较高饱和度才判定为红色
            if edge_s > 80:
                return "red"
            else:
                return "solid"
        elif 150 <= edge_h <= 178:
            return "solid"  # 粉色
        elif 12 < edge_h <= 22:
            return "solid"  # 橙色
        elif 22 < edge_h <= 38:
            return "solid"  # 黄色
        elif 38 < edge_h <= 88:
            return "solid"  # 绿色
        elif 88 < edge_h <= 132:
            return "solid"  # 蓝色
        elif 132 < edge_h <= 152:
            return "solid"  # 紫色
        else:
            return "solid" if edge_s > 35 else None

    @staticmethod
    def _type_to_name(ball_type: str) -> str:
        mapping = {"cue": "白球(母球)", "solid": "全色球", "stripe": "花色球",
                   "red": "红球", "black": "黑八", "color": "彩球", "pink": "粉球",
                   "unknown": "待识别"}
        return mapping.get(ball_type, ball_type)

    @staticmethod
    def _type_to_hex(ball_type: str) -> str:
        mapping = {"cue": "#FFFFFF", "solid": "#808080", "stripe": "#808080",
                   "red": "#D03030", "black": "#101010", "color": "#808080", "pink": "#E080B0"}
        return mapping.get(ball_type, "#888888")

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
        # - H 在红色范围（0-12 或 168-180）
        # - S 饱和度较高（>80），说明是明确的红色，不是低饱和的白色
        # - V 亮度适中（>60），不要太暗
        red_h_mask = ((inner_pixels[:, 0] <= 12) | (inner_pixels[:, 0] >= 168))
        red_s_mask = inner_pixels[:, 1] > 80
        red_v_mask = inner_pixels[:, 2] > 60
        red_pixel_mask = red_h_mask & red_s_mask & red_v_mask

        red_pixel_count = np.sum(red_pixel_mask)
        total_inner_pixels = len(inner_pixels)
        red_ratio = red_pixel_count / total_inner_pixels

        # 母球红点通常占球面面积很小（0.5%~8%），不会是大片红色
        # 太小可能是噪声，太大可能是红球而非母球
        # 对小球（radius < 18）适当放宽下限，因为小球面红点占比更小
        red_ratio_lower = 0.003 if radius < 18 else 0.005
        red_ratio_upper = 0.10  # 上限略微放宽，大球可能有多个红点

        if red_ratio_lower <= red_ratio <= red_ratio_upper:
            # 进一步验证：红点应该是聚集的小斑点，而非均匀分布
            # 对小球降低最低像素数要求
            min_red_pixels = 5 if radius < 18 else 8
            if red_pixel_count >= min_red_pixels:
                return True

        # 补充：如果红色像素数量特别多（>=20）但比例偏小（因球大），也认为有红点
        # 这处理了大白球上红点比例恰好低于下限但像素数足够的情况
        if red_pixel_count >= 20 and red_ratio >= 0.002:
            return True

        return False

    def _has_white_band(self, frame: np.ndarray, cx: int, cy: int, radius: int,
                         colored_ratio_threshold: float = 0.12,
                         roi_hsv: np.ndarray = None, dist: np.ndarray = None) -> Tuple[bool, float]:
        """
        检测球的边缘区域是否存在白色环形带（花色球的核心特征）。
        
        花色球结构：上下是两个白色半球，中间是一条彩色环带。
        因此从任意角度看，球的边缘区域都会有白色像素。
        
        全色球结构：整个球是同一种颜色，边缘没有白色带。
        
        检测策略：
        - 采样球的多个环形层（从外到内）
        - 如果外圈白色占比显著高于内圈，则为花色球
        
        Returns:
            (is_stripe, stripe_confidence) 
            stripe_confidence: 0~1，越高越像花色球
        
        roi_hsv, dist: 可选，如果调用方已预计算，传入可避免重复计算
        """
        r = max(radius, 5)
        if roi_hsv is None:
            h, w = frame.shape[:2]
            y1, y2 = max(0, cy - r), min(h, cy + r)
            x1, x2 = max(0, cx - r), min(w, cx + r)
            if y2 <= y1 or x2 <= x1:
                return False, 0.0
            roi = frame[y1:y2, x1:x2]
            roi_hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)

        ball_h, ball_w = roi_hsv.shape[:2]
        if dist is None:
            ball_cx, ball_cy = ball_w // 2, ball_h // 2
            yy, xx = np.ogrid[:ball_h, :ball_w]
            dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)

        # 白色判定条件：低饱和度 + 高亮度（母球/白色区域特征）
        def white_mask(pixels):
            if len(pixels) < 5:
                return 0.0
            return np.mean((pixels[:, 1] < 60) & (pixels[:, 2] > 170))

        # 外圈环形（半径 75%-100%）：花色球此处白色明显
        outer_mask = (dist > r * 0.72) & (dist <= r)
        outer_pixels = roi_hsv[outer_mask]
        outer_white_ratio = white_mask(outer_pixels)

        # 中圈环形（半径 55%-75%）：花色球此处可能有颜色过渡
        mid_mask = (dist > r * 0.52) & (dist <= r * 0.72)
        mid_pixels = roi_hsv[mid_mask]
        mid_white_ratio = white_mask(mid_pixels)

        # 内圈（半径 0-55%）：全色球此处颜色饱和
        inner_mask = dist <= r * 0.52
        inner_pixels = roi_hsv[inner_mask]
        inner_white_ratio = white_mask(inner_pixels)

        # 有颜色像素比例（中心区域）
        inner_colored = np.mean(inner_pixels[:, 1] > 60) if len(inner_pixels) > 5 else 0

        # --- 花色球判定逻辑 ---
        # 条件1：外圈白色占比明显高于中圈（白色环形带特征）
        outer_white_drop = outer_white_ratio - mid_white_ratio

        # 条件2：中心区域有颜色（不是全白球）
        center_has_color = inner_colored > colored_ratio_threshold

        # 条件3：外圈白色占比足够高
        outer_has_white = outer_white_ratio > 0.15

        # 条件4：从外到内白色递减（环形带特征）
        white_gradient = outer_white_ratio > mid_white_ratio > inner_white_ratio

        # 综合评分
        stripe_score = 0.0
        if center_has_color:
            stripe_score += 0.25
        if outer_has_white:
            stripe_score += 0.20
        if outer_white_drop > 0.08:
            stripe_score += 0.25
        if white_gradient:
            stripe_score += 0.15
        # 外圈白色越强，越像花色球
        stripe_score += min(0.15, outer_white_ratio * 0.3)

        is_stripe = (stripe_score >= 0.45 and center_has_color)

        return is_stripe, stripe_score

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

        # 边缘区域高饱和度像素的比例（判断边缘是否有花色）
        edge_colored_ratio = np.mean(edge_pixels[:, 1] > 55) if len(edge_pixels) > 0 else 0

        # --- 母球红点检测 ---
        # --- 母球红点检测（传入预计算的 roi_hsv 和 dist_from_center，避免重复 cvtColor） ---
        has_red_dots = self._has_cue_red_dots(frame, cx, cy, radius,
                                               roi_hsv=roi_hsv, dist_from_center=dist_from_center)

        # --- 白色环形带检测（区分全色球 vs 花色球） ---
        is_stripe_ball, stripe_confidence = self._has_white_band(frame, cx, cy, radius,
                                                                   roi_hsv=roi_hsv, dist=dist_from_center)

        # --- 核心判断逻辑 ---
        # 真正母球：中心白 + 边缘也白（边缘高饱和度比例低）
        center_is_white = center_v > 185 and center_s < 55
        # 宽松白：中心偏白但受红点/阴影干扰时的判定条件
        center_is_loose_white = center_v > 165 and center_s < 75
        edge_is_white = edge_v > 175 and edge_s < 55
        edge_has_color = edge_colored_ratio > 0.15  # 边缘超过 15% 的像素有颜色

        if center_is_white:
            if edge_has_color:
                # 中心白但边缘有色 → 花色球白色面朝上！不判为母球
                pass  # 继续后面的颜色判断
            elif edge_is_white:
                # 中心白 + 边缘也白 → 真正的母球
                return "白球(母球)", "cue", 1.0
            elif has_red_dots:
                # 中心白，边缘模糊，但检测到红点 → 母球高置信度
                return "白球(母球)", "cue", 0.95
            else:
                # 中心白，边缘不够白但也没明显颜色 → 可能是母球，宽松判断
                return "白球(母球)", "cue", 0.80

        # --- 补救：center_is_white 为 False 但有红点标记 ---
        # 白球可能因红点/阴影干扰导致中心 HSV 不满足严格"白"的条件
        # 但红点是母球的强特征，结合宽松白条件做补救判断
        if has_red_dots and center_is_loose_white and not edge_has_color:
            # 有红点 + 中心偏白 + 边缘无明显颜色 → 高置信度母球
            return "白球(母球)", "cue", 0.90

        # 黑球检测：低亮度
        if center_v < 60:
            return "黑八", "black", 0.90

        # 根据色相 H 和饱和度 S 进行精细分类
        if original_type in ("cue", "black"):
            return original_name, original_type, 0.85

        # 优先用边缘颜色判断（对花色球更准确），边缘无颜色时用中心
        use_h = edge_h if edge_has_color else center_h
        use_s = edge_s if edge_has_color else center_s

        # --- 判定球的具体颜色 ---
        # if-elif 链按色相 H 排序，绿色排在黄色之前（绿色范围 40-85）
        # 因为台呢也是绿色，绿色球需要更严格的饱和度 + 中心颜色验证
        determined_name = None
        determined_type = "solid"  # 默认全色

        # 红色区域（H: 0-12 或 168-180）
        if (use_h <= 12 or use_h >= 168):
            if use_s > 100:
                determined_name, determined_type = "红球", "red"
            elif use_s > 65 and edge_has_color:
                center_is_red = ((center_h <= 12) | (center_h >= 168)) and center_s > 55
                if center_is_red:
                    determined_name, determined_type = "红球", "red"
                else:
                    determined_name, determined_type = "待识别", "solid"
            elif use_s > 65:
                determined_name, determined_type = "待识别", "solid"

        # 粉色（H: 150-178，在红色和紫色之间）
        elif 150 <= use_h <= 178 and use_s > 45:
            determined_name, determined_type = "粉球", "solid"

        # 橙色（12-22）
        elif 12 < use_h <= 22 and use_s > 55:
            determined_name, determined_type = "橙球", "solid"

        # === 绿色优先于黄色检查 ===
        # 绿色球与桌布颜色接近，核心策略：
        # 1. 球区域的绿色饱和度必然高于周围桌布（球有反光和高光面）
        # 2. 对比球中心/边缘的 S 和 V 与背景桌布区域
        # 3. 绿色球在绿通道有突出响应（BGR 空间辅助验证）
        elif 40 < use_h <= 88 and use_s > 25:
            # --- 第一步：收集球区域的完整像素统计 ---
            all_mask = dist_from_center <= r
            all_pixels = roi_hsv[all_mask]
            
            # 绿色像素（H: 38-88, S>35）：球面上的绿色成分
            green_in_ball = ((all_pixels[:, 0] > 38) & (all_pixels[:, 0] <= 88) & 
                            (all_pixels[:, 1] > 35))
            green_ball_ratio = np.mean(green_in_ball) if len(all_pixels) > 10 else 0
            
            # 中高饱和度绿色（H: 38-88, S>55）：球的"核心绿色"成分
            vivid_green = ((all_pixels[:, 0] > 38) & (all_pixels[:, 0] <= 88) & 
                          (all_pixels[:, 1] > 55))
            vivid_green_ratio = np.mean(vivid_green) if len(all_pixels) > 10 else 0
            
            # --- 第二步：BGR 辅助验证 ---
            # 绿色球在 BGR 空间的 G 通道明显高于 R 和 B
            roi_bgr = roi[all_mask] if len(all_mask) > 0 else np.array([])
            bgr_green_boost = 0
            if len(roi_bgr) > 10:
                g_median = np.median(roi_bgr[:, 1])  # G 通道
                r_median = np.median(roi_bgr[:, 2])  # R 通道
                b_median = np.median(roi_bgr[:, 0])  # B 通道
                if r_median > 0:
                    bgr_green_boost = (g_median - max(r_median, b_median)) / r_median
            
            # --- 第四步：桌布排除检查 ---
            # 如果球的颜色与周围背景几乎一样，那就是桌布，不是球
            bg_s_vs_ball = 0
            ball_vs_bg_similar = False  # 标记：球和背景太像
            bg_cy, bg_cx = cy, cx
            bg_r = r + 18
            bg_y1, bg_y2 = max(0, bg_cy - bg_r), min(h, bg_cy + bg_r)
            bg_x1, bg_x2 = max(0, bg_cx - bg_r), min(w, bg_cx + bg_r)
            if bg_y2 > bg_y1 and bg_x2 > bg_x1:
                bg_roi = frame[bg_y1:bg_y2, bg_x1:bg_x2]
                bg_hsv = cv2.cvtColor(bg_roi, cv2.COLOR_BGR2HSV)
                bg_h, bg_w = bg_hsv.shape[:2]
                bg_cy2, bg_cx2 = bg_h // 2, bg_w // 2
                bg_yy, bg_xx = np.ogrid[:bg_h, :bg_w]
                bg_dist = np.sqrt((bg_xx - bg_cx2)**2 + (bg_yy - bg_cy2)**2)
                bg_ring_mask = (bg_dist > r + 3) & (bg_dist <= bg_r)
                bg_pixels = bg_hsv[bg_ring_mask]
                if len(bg_pixels) > 20:
                    bg_s_median = np.median(bg_pixels[:, 1])
                    bg_v_median = np.median(bg_pixels[:, 2])
                    bg_h_median = np.median(bg_pixels[:, 0])
                    ball_s_median = np.median(all_pixels[:, 1]) if len(all_pixels) > 0 else 0
                    ball_v_median = np.median(all_pixels[:, 2]) if len(all_pixels) > 0 else 0
                    ball_h_median = np.median(all_pixels[:, 0]) if len(all_pixels) > 0 else 0
                    bg_s_vs_ball = ball_s_median - bg_s_median
                    # 关键：球与背景的色相、饱和度、亮度都很接近 → 桌布
                    if (abs(ball_h_median - bg_h_median) < 10 and
                            abs(ball_s_median - bg_s_median) < 8 and
                            abs(ball_v_median - bg_v_median) < 12):
                        ball_vs_bg_similar = True
                else:
                    bg_s_vs_ball = 0
            else:
                bg_s_vs_ball = 0

            # 如果球和背景几乎一样，直接排除（不是球，是桌布）
            if ball_vs_bg_similar:
                pass  # 不判定为绿色，继续检查其他颜色
            else:
                # --- 第五步：综合判定 ---
                center_is_green = (38 < center_h <= 88) and center_s > 30
                center_vivid = (38 < center_h <= 88) and center_s > 55
                
                # 条件组合评分：
                green_score = 0.0
                if center_is_green:
                    green_score += 0.25
                if center_vivid:
                    green_score += 0.15
                if green_ball_ratio > 0.12:
                    green_score += 0.20
                if vivid_green_ratio > 0.06:
                    green_score += 0.15
                if bg_s_vs_ball > 5:
                    green_score += 0.10
                if bg_s_vs_ball > 12:
                    green_score += 0.10
                if bgr_green_boost > 0.08:
                    green_score += 0.10
                if bgr_green_boost > 0.15:
                    green_score += 0.05
                
                # 通过阈值：需要足够多证据
                if green_score >= 0.35:
                    determined_name, determined_type = "绿球", "solid"

        # 黄色（22-40）—— 如果上面绿色没匹配，再检查黄色
        if determined_name is None and 22 < use_h <= 40 and use_s > 55:
            determined_name, determined_type = "黄球", "solid"

        # 绿色回退（40-88）—— 宽松条件，针对非常接近桌布颜色的绿色球
        if determined_name is None and 40 < use_h <= 88 and use_s > 20:
            # 放宽 H 范围和 S 阈值，但要求球区域绿色占比足够高
            all_mask2 = dist_from_center <= r
            all_pixels2 = roi_hsv[all_mask2]
            if len(all_pixels2) > 10:
                # 极宽松绿色判定（H: 35-92, S>30）
                green_loose = ((all_pixels2[:, 0] > 35) & (all_pixels2[:, 0] <= 92) & 
                              (all_pixels2[:, 1] > 30))
                green_loose_ratio = np.mean(green_loose)
                # 中心区域也要有一定绿色
                center_loose = (35 < center_h <= 92) and center_s > 25
                # 球的 S 中位数 > 背景 S（通过 BGR 间接验证）
                roi_bgr2 = roi[all_mask2]
                if len(roi_bgr2) > 10:
                    g_med = np.median(roi_bgr2[:, 1])
                    r_med = np.median(roi_bgr2[:, 2]) + 1
                    b_med = np.median(roi_bgr2[:, 0])
                    g_advantage = (g_med - max(r_med, b_med)) / r_med
                else:
                    g_advantage = 0
                
                # 综合判断：绿色像素占比高 + 中心偏绿 + G通道优势
                if green_loose_ratio > 0.22 and center_loose and g_advantage > 0.04:
                    determined_name, determined_type = "绿球", "solid"
                elif green_loose_ratio > 0.30 and center_loose:
                    determined_name, determined_type = "绿球", "solid"

        # 蓝色（88-132）
        if determined_name is None and 88 < use_h <= 132 and use_s > 35:
            # 验证：排除与桌布颜色太接近的假球
            all_mask_b = dist_from_center <= r
            all_b = roi_hsv[all_mask_b]
            if len(all_b) > 10:
                bg_r2 = r + 18
                by1, by2 = max(0, cy - bg_r2), min(h, cy + bg_r2)
                bx1, bx2 = max(0, cx - bg_r2), min(w, cx + bg_r2)
                is_bg_similar = False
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
                if not is_bg_similar:
                    determined_name, determined_type = "蓝球", "solid"

        # 紫色（132-152）
        if determined_name is None and 132 < use_h <= 152 and use_s > 40:
            # 验证：排除与边框颜色太接近的假球
            all_mask_p = dist_from_center <= r
            all_p = roi_hsv[all_mask_p]
            if len(all_p) > 10:
                bg_r3 = r + 18
                py1, py2 = max(0, cy - bg_r3), min(h, cy + bg_r3)
                px1, px2 = max(0, cx - bg_r3), min(w, cx + bg_r3)
                is_bg_similar = False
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
                if not is_bg_similar:
                    determined_name, determined_type = "紫球", "solid"

        # 最终回退
        if determined_name is None:
            determined_name, determined_type = "待识别", original_type

        # --- 关键修正：如果判定为全色球，但检测到白色环形带 → 改为花色球 ---
        if determined_type == "solid" and determined_name != "待识别" and is_stripe_ball:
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
        """创建桌面区域掩码，大幅内缩以排除边框（边框颜色容易被误判为球）"""
        mask = np.zeros(frame.shape[:2], dtype=np.uint8)
        if len(table_info.table_corners) >= 4:
            pts = np.array(table_info.table_corners, dtype=np.int32)
            # 内缩 12%，排除棕色木质边框
            center = np.mean(pts, axis=0)
            shrunk_pts = (pts * 0.88 + center * 0.12).astype(np.int32)
            cv2.fillPoly(mask, [shrunk_pts], 255)
        else:
            mask = np.ones(frame.shape[:2], dtype=np.uint8) * 255
        return mask

    def _deduplicate_candidates(self, candidates):
        """NMS 去重：重叠球保留质量更好的（按颜色优先级）"""
        if len(candidates) <= 1:
            return candidates

        # 颜色优先级：具体颜色 > 白球/黑球（它们可能误匹配），unknown 最低
        priority = {"red": 1, "solid": 2, "black": 3, "cue": 4, "unknown": 6}

        keep = []
        # 按优先级 + 半径排序
        sorted_cands = sorted(candidates, key=lambda c: (
            priority.get(c[5], 5),  # ball_type 优先
            -c[2]  # 半径大的优先
        ))

        for cand in sorted_cands:
            cx, cy, r = cand[0], cand[1], cand[2]
            overlap = False
            for k in keep:
                kx, ky, kr = k[0], k[1], k[2]
                dist = np.sqrt((cx - kx)**2 + (cy - ky)**2)
                # 放宽：中心距小于较大半径的 90% 视为重叠（原 60% 太严）
                if dist < max(r, kr) * 0.9:
                    overlap = True
                    break
            if not overlap:
                keep.append(cand)

        return keep

    def _limit_red_balls(self, frame: np.ndarray, balls: List[Ball]) -> List[Ball]:
        """
        中式八球中全红球最多只有 2 颗（3号和11号），其余被误标为"红球"的
        通常是半色球（如棕/橙/紫色球在特定光照下被误判）。
        
        策略：当红球超过 2 颗时，按"红色置信度"排序，只保留前 2 颗，
        其余降级为 "solid" 类型并标注为"待识别"。
        """
        red_balls = [b for b in balls if b.ball_type == "red"]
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

        # 红色像素（H: 0-12 或 168-180，S > 60）
        red_h = (center_pixels[:, 0] <= 12) | (center_pixels[:, 0] >= 168)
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

        edge_red_h = (edge_pixels[:, 0] <= 12) | (edge_pixels[:, 0] >= 168)
        edge_red_s = edge_pixels[:, 1] > 60
        edge_red_v = edge_pixels[:, 2] > 50
        edge_red_count = np.sum(edge_red_h & edge_red_s & edge_red_v)
        edge_red_ratio = edge_red_count / len(edge_pixels)

        # 综合分数：中心红色占比权重 0.6，边缘红色占比权重 0.4
        purity = center_red_ratio * 0.6 + edge_red_ratio * 0.4
        return min(1.0, purity)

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
            if b.ball_type in ("cue", "black", "stripe"):
                if b.confidence < 0.35:
                    b.confidence = 1.0
                continue

            # 已在 _refine_ball_color 中设定了足够的置信度，跳过重复计算
            if b.confidence >= 0.35:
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
                red_in_center = ((center_h <= 12) | (center_h >= 168)) and center_s > 70
                if not red_in_center:
                    confidence -= 0.30  # 中心不红，可能不是全红球
                else:
                    confidence += 0.10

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
# 击球路线计算
# ============================================================

class ShotPathCalculator:
    """计算击球路线"""

    @staticmethod
    def calculate(cue_ball: Ball, target_ball: Ball, pocket: Pocket) -> dict:
        """计算母球→目标球→袋口的路线"""
        x1, y1, r1 = cue_ball.x, cue_ball.y, cue_ball.radius
        x2, y2, r2 = target_ball.x, target_ball.y, target_ball.radius
        x3, y3, r3 = pocket.x, pocket.y, pocket.radius

        # 目标球到袋口距离
        dx = x3 - x2
        dy = y3 - y2
        dist = np.sqrt(dx**2 + dy**2) or 1.0

        # 撞击点：从袋口方向，目标球后方 (r1+r2) 处
        impact_x = x2 - dx * (r1 + r2) / dist
        impact_y = y2 - dy * (r1 + r2) / dist

        # 计算瞄准线（母球→撞击点）
        aim_dx = impact_x - x1
        aim_dy = impact_y - y1
        aim_dist = np.sqrt(aim_dx**2 + aim_dy**2) or 1.0

        # 角度
        aim_angle = np.degrees(np.arctan2(-aim_dy, aim_dx)) % 360

        return {
            "target_line": {"from": [x2, y2], "to": [x3, y3]},
            "cue_line": {"from": [x1, y1], "to": [impact_x, impact_y]},
            "impact_point": [impact_x, impact_y],
            "aim_angle_deg": round(aim_angle, 1),
            "distance_cue_to_impact": round(aim_dist, 1),
            "distance_target_to_pocket": round(dist, 1),
        }

    @staticmethod
    def find_best_shot(balls: List[Ball], pockets: List[Pocket]) -> Optional[dict]:
        """找最佳击球方案：找离袋口最近的目标球"""
        cue_ball = next((b for b in balls if b.ball_type == "cue"), None)
        if not cue_ball:
            return None

        best_score = float("inf")
        best_shot = None

        for target in balls:
            if target.ball_type == "cue" or target.ball_type == "black":
                continue
            for pocket in pockets:
                # 目标球到袋口距离
                dist = np.sqrt((target.x - pocket.x)**2 + (target.y - pocket.y)**2)
                if dist < best_score:
                    best_score = dist
                    best_shot = (cue_ball, target, pocket)

        if best_shot:
            return ShotPathCalculator.calculate(*best_shot)
        return None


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

    # 根据检测颜色名生成更精确的标注（颜色名 + 类型）
    @staticmethod
    def _get_ball_label(ball: Ball) -> str:
        """根据球的颜色名和类型生成中文标注标签，低置信度标注为待识别"""
        color_name = ball.color_name
        ball_type = ball.ball_type
        confidence = ball.confidence

        # 待识别 / 低置信度
        if color_name == "待识别" or confidence < 0.35:
            return "待识别"

        # 优先使用检测到的具体颜色名
        # 颜色名可能包含括号中的额外信息，取括号前的部分
        short_name = color_name.split("(")[0].strip()

        # 如果颜色名已经足够描述（如"白球(母球)"→"母球"），直接返回
        if ball_type == "cue":
            return "母球"
        elif ball_type == "black":
            return "黑八"
        elif ball_type == "red":
            # 高置信度红球才标注为红球
            if confidence >= 0.50:
                return "红球"
            else:
                return "待识别"
        elif ball_type in ("solid", "stripe"):
            # 中式八球：显示具体颜色 + 全色/花色
            type_hint = "全" if ball_type == "solid" else "花"
            color_map = {
                "黄球": "黄", "蓝球": "蓝", "红球": "红", "紫球/粉球": "紫",
                "橙球": "橙", "绿球": "绿", "粉球": "粉", "黑球": "黑", "白球": "白",
                "紫球": "紫",
            }
            if short_name in color_map and confidence >= 0.40:
                simple = color_map[short_name]
                return f"{simple}({type_hint})"
            elif confidence >= 0.50:
                return f"{short_name[:2]}({type_hint})" if len(short_name) >= 2 else f"{short_name}({type_hint})"
            else:
                return "待识别"
        elif ball_type == "color":
            # 斯诺克彩球
            if confidence >= 0.40:
                return short_name if short_name else "彩球"
            else:
                return "待识别"
        else:
            return short_name if short_name and confidence >= 0.35 else "待识别"

    def draw(self, frame: np.ndarray, balls: List[Ball],
             pockets: List[Pocket], table_info: TableInfo,
             game_type: str, shot: Optional[dict] = None) -> np.ndarray:
        vis = frame.copy()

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

        # 3. 绘制球体
        for b in balls:
            color = self.TYPE_COLORS.get(b.ball_type, (128, 128, 128))
            cv2.circle(vis, (int(b.x), int(b.y)), int(b.radius), color, 2)
            cv2.circle(vis, (int(b.x), int(b.y)), 2, color, -1)

            # 生成中文标注（用 PIL 渲染中文文字贴到 OpenCV 图像上）
            label = self._get_ball_label(b)
            label_img = self._render_chinese_text(label, color)
            if label_img is not None:
                lh, lw = label_img.shape[:2]
                lx = int(b.x) + int(b.radius) + 4
                ly = int(b.y) - lh // 2
                # 边界保护
                lx = min(lx, vis.shape[1] - lw - 2)
                ly = max(ly, 2)
                ly = min(ly, vis.shape[0] - lh - 2)
                # Alpha 混合贴到画面上
                if label_img.shape[2] == 4:
                    alpha = label_img[:, :, 3:4] / 255.0
                    roi = vis[ly:ly+lh, lx:lx+lw]
                    vis[ly:ly+lh, lx:lx+lw] = (alpha * label_img[:, :, :3] + (1 - alpha) * roi).astype(np.uint8)
                else:
                    vis[ly:ly+lh, lx:lx+lw] = label_img[:, :, :3]

        # 4. 绘制击球路线
        if shot:
            tl = shot.get("target_line", {})
            cl = shot.get("cue_line", {})
            ip = shot.get("impact_point", [0, 0])

            if tl:
                p1 = (int(tl["from"][0]), int(tl["from"][1]))
                p2 = (int(tl["to"][0]), int(tl["to"][1]))
                cv2.arrowedLine(vis, p1, p2, (0, 255, 0), 2, tipLength=0.08)

            if cl:
                p1 = (int(cl["from"][0]), int(cl["from"][1]))
                p2 = (int(cl["to"][0]), int(cl["to"][1]))
                cv2.arrowedLine(vis, p1, p2, (0, 0, 255), 2, tipLength=0.08)

            cv2.circle(vis, (int(ip[0]), int(ip[1])), 6, (0, 200, 255), -1)

        # 5. 信息叠加
        cv2.putText(vis, f"Game: {game_type}", (10, 30),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        cv2.putText(vis, f"Balls: {len(balls)}", (10, 60),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)

        return vis

    @staticmethod
    def _render_chinese_text(text: str, bgr_color: tuple, font_size: int = 16) -> Optional[np.ndarray]:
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

    def __init__(self, video_path: str, output_dir: str = "output"):
        self.video_path = video_path
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # 初始化模块
        self.table_detector = TableDetector()
        self.pocket_detector = PocketDetector()
        self.ball_detector = BallDetector()
        self.classifier = GameTypeClassifier()
        self.shot_calc = ShotPathCalculator()
        self.visualizer = Visualizer()

        # 结果存储
        self.session = None

    def process(self, process_every_n_frames: int = 5, show_preview: bool = False):
        """处理视频"""
        cap = cv2.VideoCapture(self.video_path)
        if not cap.isOpened():
            raise RuntimeError(f"无法打开视频: {self.video_path}")

        # 重置母球锁定状态（新视频从头开始）
        self.ball_detector._locked_cue_position = None
        self.ball_detector._locked_cue_radius = None
        self.ball_detector._cue_lock_frames = 0

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        duration = total_frames / fps if fps > 0 else 0

        print(f"\n{'='*60}")
        print(f"  台球桌面识别系统")
        print(f"{'='*60}")
        print(f"  视频: {Path(self.video_path).name}")
        print(f"  分辨率: {width}x{height}")
        print(f"  总帧数: {total_frames} | FPS: {fps:.2f} | 时长: {duration:.1f}s")
        print(f"  处理间隔: 每 {process_every_n_frames} 帧")
        print(f"  固定桌面: 是（首帧锁定）")
        print(f"{'='*60}\n")

        # 初始化输出视频
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out_video_path = str(self.output_dir / "annotated_output.mp4")
        out_writer = cv2.VideoWriter(out_video_path, fourcc, fps / process_every_n_frames,
                                     (width, height))

        self.session = SessionResult(
            video_path=self.video_path,
            total_frames=total_frames,
            fps=fps,
            duration_sec=duration
        )

        # 统计玩法判定
        game_type_votes = defaultdict(int)
        frame_idx = 0
        processed_count = 0

        # 固定桌面/袋口（固定机位模式）
        locked_table_info: Optional[TableInfo] = None
        locked_pockets: Optional[List[Pocket]] = None

        while True:
            ret, frame = cap.read()
            if not ret:
                break

            if frame_idx % process_every_n_frames != 0:
                frame_idx += 1
                continue

            timestamp = frame_idx / fps if fps > 0 else 0

            # --- 1. 桌面检测 ---
            if locked_table_info is not None:
                table_info = locked_table_info
                pockets = locked_pockets  # type: ignore
            else:
                table_info = self.table_detector.detect(frame)
                pockets = self.pocket_detector.detect(frame, table_info)
                if len(table_info.table_corners) >= 4:
                    locked_table_info = table_info
                    locked_pockets = pockets
                    print(f"  🔒 桌面已锁定（帧 #{frame_idx}）: "
                          f"{len(table_info.table_corners)} 个角点, "
                          f"尺寸 {table_info.table_width:.0f}x{table_info.table_height:.0f}px")
                    print(f"     袋口: " + ", ".join(
                        [f"P{p.pocket_id}({p.x:.0f},{p.y:.0f})" for p in pockets]))

            # --- 2. 球体检测 ---
            table_info.pockets = pockets  # 临时挂载供袋口过滤使用
            balls = self.ball_detector.detect(frame, table_info)

            # --- 3. 玩法分类 ---
            gt = self.classifier.classify(balls)
            game_type_votes[gt.value] += 1

            # --- 4. 击球建议（已禁用） ---
            shot = None  # self.shot_calc.find_best_shot(balls, pockets)

            # --- 5. 构建帧结果 ---
            frame_result = FrameResult(
                frame_index=frame_idx,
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
                } for p in pockets],
                shot_suggestion=shot
            )
            self.session.frames.append(frame_result)

            # --- 7. 可视化 ---
            vis_frame = self.visualizer.draw(frame, balls, pockets, table_info, gt.value, shot)
            out_writer.write(vis_frame)

            if show_preview:
                cv2.imshow("Billiard Recognition", cv2.resize(vis_frame, (960, 540)))
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break

            processed_count += 1
            if processed_count % 20 == 0:
                print(f"  进度: {frame_idx}/{total_frames} 帧 "
                      f"({100*frame_idx/max(total_frames,1):.1f}%) | "
                      f"检测到 {len(balls)} 颗球 | 玩法: {gt.value}")

            frame_idx += 1

        cap.release()
        out_writer.release()
        if show_preview:
            cv2.destroyAllWindows()

        # 最终玩法判定（取多数投票）
        final_game_type = max(game_type_votes, key=game_type_votes.get) if game_type_votes else "unknown"
        self.session.game_type = final_game_type

        print(f"\n  处理完成! 共处理 {processed_count} 帧")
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
                "table_height_px": fr.table_info.get("height_px", 0),
                "shot_suggestion": fr.shot_suggestion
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
                         process_every_n_frames: int = 3,
                         show_preview: bool = False,
                         max_fps: float = 30):
        """
        实时处理视频并通过 WebSocket 推送帧数据到 Node.js 中继服务器，
        再由服务器转发给微信小程序。

        使用原始 TCP + WebSocket 帧编码直接发送到 server.js 的 8081 端口，
        模拟 BCVE 引擎的通信协议。

        Args:
            server_host: Node.js 服务器地址
            server_port: Node.js 服务器端口 (默认 8081)
            process_every_n_frames: 每N帧处理一次
            show_preview: 是否显示预览窗口
            max_fps: 最大推送帧率
        """
        print(f"\n{'='*60}")
        print(f"  台球实时识别 → 微信小程序推送模式")
        print(f"  目标服务器: ws://{server_host}:{server_port}")
        print(f"  处理间隔: 每 {process_every_n_frames} 帧")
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

        # 重置母球锁定状态（新视频从头开始）
        self.ball_detector._locked_cue_position = None
        self.ball_detector._locked_cue_radius = None
        self.ball_detector._cue_lock_frames = 0

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        print(f"  视频: {Path(self.video_path).name}")
        print(f"  分辨率: {width}x{height} | FPS: {fps:.2f}")
        print(f"  总帧数: {total_frames}")
        print(f"  按 'q' 退出预览, 按 'Ctrl+C' 停止推送\n")

        # 帧率控制
        frame_interval = 1.0 / max_fps if max_fps > 0 else 0
        last_send_time = 0

        frame_idx = 0
        pushed_count = 0

        # 固定桌面/袋口（固定机位模式，首帧锁定）
        locked_table_info: Optional[TableInfo] = None
        locked_pockets: Optional[List[Pocket]] = None

        try:
            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                if frame_idx % process_every_n_frames != 0:
                    frame_idx += 1
                    continue

                timestamp = frame_idx / fps if fps > 0 else 0

                # --- 检测 ---
                if locked_table_info is not None:
                    table_info = locked_table_info
                    pockets = locked_pockets  # type: ignore
                else:
                    table_info = self.table_detector.detect(frame)
                    pockets = self.pocket_detector.detect(frame, table_info)
                    if len(table_info.table_corners) >= 4:
                        locked_table_info = table_info
                        locked_pockets = pockets
                        print(f"  🔒 桌面已锁定（帧 #{frame_idx}）: "
                              f"{len(table_info.table_corners)} 个角点, "
                              f"尺寸 {table_info.table_width:.0f}x{table_info.table_height:.0f}px")
                        print(f"     袋口: " + ", ".join(
                            [f"P{p.pocket_id}({p.x:.0f},{p.y:.0f})" for p in pockets]))

                balls = self.ball_detector.detect(frame, table_info)
                # 将 pockets 临时挂到 table_info 上供 BallDetector 袋口过滤使用
                table_info.pockets = pockets
                gt = self.classifier.classify(balls)

                # --- 帧率控制 ---
                current_time = time.time()
                elapsed = current_time - last_send_time
                if elapsed < frame_interval:
                    time.sleep(frame_interval - elapsed)
                last_send_time = time.time()

                # --- 生成标注可视化图片（base64编码） ---
                shot = None  # self.shot_calc.find_best_shot(balls, pockets)  # 击球路径已禁用
                vis_frame = self.visualizer.draw(frame, balls, pockets, table_info, gt.value, shot)
                # 缩小尺寸再编码，平衡画质和数据量
                preview_h = 1080  # 1080p 原版画质
                preview_w = int(vis_frame.shape[1] * preview_h / vis_frame.shape[0])
                vis_preview = cv2.resize(vis_frame, (preview_w, preview_h))
                _, vis_buffer = cv2.imencode('.jpg', vis_preview, [cv2.IMWRITE_JPEG_QUALITY, 90])  # 高清画质
                vis_base64 = base64.b64encode(vis_buffer).decode('utf-8')

                # --- 构建推送数据（兼容 server.js BCVE 格式） ---
                frame_data = {
                    "type": "frame",
                    "frameNumber": frame_idx,
                    "timestamp": round(timestamp, 2),
                    "gameType": gt.value,
                    "originalImage": vis_base64,
                    "processedImage": vis_base64,
                    "videoWidth": vis_preview.shape[1],
                    "videoHeight": vis_preview.shape[0],
                    "balls": [{
                        "id": b.ball_id,
                        "x": round(b.x, 1),
                        "y": round(b.y, 1),
                        "radius": round(b.radius, 1),
                        "color": b.color_hex,
                        "colorName": b.color_name,
                        "ballType": b.ball_type,
                        "confidence": b.confidence,
                        "pocketed": False
                    } for b in balls],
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
                    "engineState": "running",
                    "serverTimestamp": int(time.time() * 1000)
                }

                # --- 发送 ---
                try:
                    json_str = json.dumps(frame_data, ensure_ascii=False)
                    data_len = len(json_str.encode('utf-8'))
                    if pushed_count < 3:
                        print(f"  [调试] 帧 #{frame_idx} JSON大小: {data_len} 字节, 图片大小: {len(vis_base64)} 字符")
                    self._send_ws_frame(ws_sock, json_str)
                    pushed_count += 1
                except Exception as e:
                    print(f"  [发送失败] 帧 #{frame_idx}: {e}")
                    import traceback
                    traceback.print_exc()
                    break

                # --- 预览 ---
                if show_preview:
                    shot = None  # self.shot_calc.find_best_shot(balls, pockets)  # 击球路径已禁用
                    vis = self.visualizer.draw(frame, balls, pockets, table_info, gt.value, shot)
                    cv2.imshow("Billiard Live Stream", cv2.resize(vis, (960, 540)))
                    if cv2.waitKey(1) & 0xFF == ord('q'):
                        break

                if pushed_count % 30 == 0:
                    print(f"  已推送: {pushed_count} 帧 | 当前帧: #{frame_idx} | "
                          f"检测到 {len(balls)} 颗球 | 玩法: {gt.value}")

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
    parser.add_argument("-n", "--every", type=int, default=5,
                       help="每N帧处理一次 (默认: 5)")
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

    args = parser.parse_args()

    if not os.path.exists(args.video):
        print(f"错误: 视频文件不存在: {args.video}")
        sys.exit(1)

    system = BilliardRecognitionSystem(args.video, output_dir=args.output)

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
