"""大地图配准：把贝果画布坐标映射到游戏大地图界面的屏幕坐标。

大地图界面里，可行走区域画成深色块，形状和贝果底图的实心区域一致。
这里把两者当作二值图做配准：先在缩小的图上按缩放比例整体搜索，再用 ECC 精修；
大地图被拖动或缩放后，用上一帧的结果做初值，逐帧追踪；追踪接不上（拖得太快）时，
先在上一帧缩放上重找平移，还不行再整体搜索。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import cv2
import numpy as np
from PIL import Image

if TYPE_CHECKING:
    from collections.abc import Iterable

    from cv2.typing import MatLike

SCREEN_WIDTH: int = 1920
SCREEN_HEIGHT: int = 1080

UI_RECTS: tuple[tuple[int, int, int, int], ...] = (
    (0, 0, 1920, 110),
    (50, 110, 490, 285),
    (175, 285, 370, 320),
    (1385, 110, 1865, 970),
    (1555, 970, 1700, 1020),
    (705, 985, 1220, 1060),
    (50, 870, 250, 980),
    (1740, 980, 1860, 1065),
)
"""大地图界面里固定不动的面板与按键提示（1080p：左、上、右、下），兼容键鼠与手柄界面，不参与配准也不画点位。"""

OPEN_PROBES: tuple[tuple[int, int, int, int], ...] = (
    (1540, 28, 1590, 72),  # 键鼠界面
    (1470, 28, 1520, 72),  # 手柄界面
)
"""「图例」按钮上蓝色圆所在区域（1080p），只有大地图界面才有。"""

OPEN_MIN_RATIO: float = 0.15
"""探测区域里蓝色像素占比达到它才认为大地图已打开（大地图实测约 0.35，其他画面为 0）。"""

DARK_THRESHOLD: int = 110
"""大地图里灰度低于它的像素算作可行走区域。"""

FINE_FACTOR: float = 0.25
"""ECC 精修用的缩小倍数。"""

COARSE_FACTOR: float = 0.0625
"""整体搜索用的缩小倍数。"""

SCALE_MIN: float = 0.55
SCALE_MAX: float = 4.2
SCALE_STEP: float = 1.08
"""整体搜索的缩放范围和步长（大地图像素 / 画布像素），覆盖大地图缩放条全程。"""

STATIC_DIFF_THRESHOLD: float = 0.002
"""有效区域内暗区变化占比低于它时认为地图未移动，直接沿用上一帧结果。"""

SEARCH_CANDIDATES: int = 3
"""整体搜索后保留几个候选交给 ECC 精修。"""

MIN_SOLID_RATIO: float = 0.05
"""整体搜索时，窗口里底图实心像素至少占模板暗区的这个比例，否则分数不可信。"""

BLUR_SIGMA: float = 2.0
"""二值图的高斯模糊，加宽 ECC 的收敛范围。"""

ECC_ITERATIONS: int = 40
ECC_EPSILON: float = 1e-4
ECC_PASSES: int = 2
"""ECC 最多连跑几轮：一轮没收敛到位时，用上一轮结果接着精修。"""

ACCEPT_SCORE: float = 0.6
"""整体搜索后，ECC 相关系数达到它才接受（样例实测 0.83~0.88，错位时约 0.55）。"""

TRACK_SCORE: float = 0.7
"""沿用上一帧结果追踪时更严：地图被拖快时 ECC 可能收敛到错位的局部最优，分数在 0.6 左右。"""

MAX_SKEW: float = 1.25
"""仿射变换两个方向缩放的最大比值，超过说明配准跑偏。"""


@dataclass(frozen=True)
class BigMapPose:
    """画布坐标到大地图屏幕坐标（1080p）的变换：``x' = a*x + b*y + tx``，``y' = c*x + d*y + ty``。"""

    map_id: str
    """配准命中的贝果地图标识。"""

    matrix: tuple[float, float, float, float, float, float]
    """``(a, b, tx, c, d, ty)``。"""

    score: float = 0.0
    """ECC 相关系数。"""

    timestamp: float = field(default_factory=time.monotonic, compare=False)
    """截图时刻（``time.monotonic`` 秒）。"""

    @property
    def scale(self) -> float:
        """大地图像素 / 画布像素。"""
        a, b, _, c, d, _ = self.matrix
        return float(abs(a * d - b * c) ** 0.5)

    def project(self, x: float, y: float) -> tuple[float, float]:
        """画布坐标换成 1080p 屏幕坐标。"""
        a, b, tx, c, d, ty = self.matrix
        return a * x + b * y + tx, c * x + d * y + ty


def is_big_map_open(screen_rgb: MatLike) -> bool:
    """判断当前画面是不是局内大地图：看「图例」按钮上的蓝色圆（兼容键鼠与手柄界面）。"""
    if screen_rgb.ndim != 3:
        return False
    for left, top, right, bottom in OPEN_PROBES:
        patch = screen_rgb[top:bottom, left:right]
        if patch.size == 0:
            continue
        red, green, blue = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
        blue_mask = (red < 90) & (green > 120) & (blue > 180)
        if float(blue_mask.mean()) >= OPEN_MIN_RATIO:
            return True
    return False


def build_canvas_masks(layers: Iterable[tuple[str, object, tuple[int, int]]]) -> dict[str, MatLike]:
    """把每张地图的各层底图按偏移合成实心区域图。

    Args:
        layers: ``(地图标识, 底图路径, 偏移)``，底图用透明通道表示有没有地形。

    Returns:
        地图标识 -> float32 的 0/1 图，坐标系就是贝果画布。
    """
    placed: dict[str, list[tuple[MatLike, tuple[int, int]]]] = {}
    for map_id, path, origin in layers:
        alpha = np.array(Image.open(path).convert('RGBA'))[:, :, 3]
        placed.setdefault(map_id, []).append((alpha > 128, origin))
    masks: dict[str, MatLike] = {}
    for map_id, items in placed.items():
        width = max(origin[0] + solid.shape[1] for solid, origin in items)
        height = max(origin[1] + solid.shape[0] for solid, origin in items)
        canvas = np.zeros((height, width), np.float32)
        for solid, (ox, oy) in items:
            region = canvas[oy:oy + solid.shape[0], ox:ox + solid.shape[1]]
            np.maximum(region, solid.astype(np.float32), out=region)
        masks[map_id] = canvas
    return masks


def _valid_mask(factor: float) -> MatLike:
    """界面面板以外的区域，uint8，255 表示可用。"""
    mask = np.full((round(SCREEN_HEIGHT * factor), round(SCREEN_WIDTH * factor)), 255, np.uint8)
    for left, top, right, bottom in UI_RECTS:
        mask[round(top * factor):round(bottom * factor), round(left * factor):round(right * factor)] = 0
    return mask


@dataclass(frozen=True)
class _CoarseTemplate:
    """整体搜索用的模板：缩小后的大地图暗区（面板置 0）。"""

    dark: MatLike

    energy: float
    """暗区像素的平方和，余弦相似度的分母要用。"""

    inv_sqrt_energy: float
    """``1 / sqrt(energy)``，避免每次匹配重复开方。"""

    @staticmethod
    def build(coarse_dark: MatLike, coarse_valid_f32: MatLike) -> _CoarseTemplate | None:
        """暗区全被面板盖住或画面里没有暗区时返回 None。"""
        dark = coarse_dark * coarse_valid_f32
        energy = float((dark * dark).sum())
        if energy <= 0:
            return None
        return _CoarseTemplate(dark, energy, 1.0 / (energy ** 0.5))


@dataclass(frozen=True)
class _CoarseScaleEntry:
    """某张地图在固定缩放比例下的预计算粗匹配数据。"""

    scale: float
    padded: MatLike
    window: MatLike
    inv_sqrt_window: MatLike


class BigMapRegistrar:
    """把大地图截图配准到贝果画布。构造时预计算多尺度粗匹配模板，追踪状态由调用方用 ``previous`` 传入。"""

    def __init__(self, canvases: dict[str, MatLike]) -> None:
        """
        Args:
            canvases: ``build_canvas_masks`` 的结果。
        """
        self._fine_canvas: dict[str, MatLike] = {}
        for map_id, canvas in canvases.items():
            small = cv2.resize(canvas, None, fx=FINE_FACTOR, fy=FINE_FACTOR, interpolation=cv2.INTER_AREA)
            self._fine_canvas[map_id] = cv2.GaussianBlur(small, (0, 0), BLUR_SIGMA)
        self._canvases: dict[str, MatLike] = canvases
        self._fine_valid: MatLike = _valid_mask(FINE_FACTOR)
        self._fine_valid_bool: MatLike = self._fine_valid > 0
        self._coarse_valid_f32: MatLike = (_valid_mask(COARSE_FACTOR) > 0).astype(np.float32)
        self._scales: list[float] = []
        scale = SCALE_MIN
        while scale <= SCALE_MAX:
            self._scales.append(scale)
            scale *= SCALE_STEP

        # 面板掩码固定不变，每个 (地图, 缩放) 的 padded 底图与窗口能量只需在构造时算一次
        th, tw = self._coarse_valid_f32.shape
        self._coarse_entries: dict[str, list[_CoarseScaleEntry]] = {}
        for map_id, canvas in canvases.items():
            entries: list[_CoarseScaleEntry] = []
            for s in self._scales:
                factor = s * COARSE_FACTOR
                scaled = cv2.resize(canvas, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
                padded = np.zeros((scaled.shape[0] + 2 * th, scaled.shape[1] + 2 * tw), np.float32)
                padded[th:th + scaled.shape[0], tw:tw + scaled.shape[1]] = scaled
                window = cv2.matchTemplate(padded * padded, self._coarse_valid_f32, cv2.TM_CCORR)
                inv_sqrt_window = (1.0 / np.sqrt(np.maximum(window, 1e-3))).astype(np.float32)
                entries.append(_CoarseScaleEntry(s, padded, window, inv_sqrt_window))
            self._coarse_entries[map_id] = entries

        self._last_fine: MatLike | None = None
        self._last_pose: BigMapPose | None = None

    @property
    def map_ids(self) -> list[str]:
        """已加载底图的地图标识。"""
        return list(self._canvases)

    def register(
        self,
        screen_rgb: MatLike,
        previous: BigMapPose | None = None,
        hint_map_id: str | None = None,
    ) -> BigMapPose | None:
        """配准一帧大地图截图。

        Args:
            screen_rgb: 1080p 的 RGB 截图。
            previous: 上一帧的结果；给了就先用它做初值追踪，失败再整体搜索。
            hint_map_id: 优先尝试的地图标识（例如打开大地图前小地图定位到的地图）。

        Returns:
            画布到屏幕的变换；认不出来时为 None。
        """
        timestamp = time.monotonic()
        gray = cv2.cvtColor(screen_rgb, cv2.COLOR_RGB2GRAY)
        fine = self._dark_map(gray, FINE_FACTOR)

        if (
            previous is not None
            and previous is self._last_pose
            and self._last_fine is not None
            and float(np.abs(fine - self._last_fine)[self._fine_valid_bool].mean()) < STATIC_DIFF_THRESHOLD
        ):
            return self._remember(fine, _stamp(previous, timestamp))

        fine_blurred = cv2.GaussianBlur(fine, (0, 0), BLUR_SIGMA)

        if previous is not None and previous.map_id in self._fine_canvas:
            pose = self._refine(previous.map_id, fine_blurred, previous.matrix, TRACK_SCORE, passes=1)
            if pose is not None:
                return self._remember(fine, _stamp(pose, timestamp))

        coarse = self._dark_map(gray, COARSE_FACTOR)
        template = _CoarseTemplate.build(coarse, self._coarse_valid_f32)
        if template is None:
            self._last_fine = None
            self._last_pose = None
            return None

        if previous is not None and previous.map_id in self._coarse_entries:
            # 地图被拖得太快时 ECC 接不上，先在上一帧缩放上重新找平移
            closest = min(self._coarse_entries[previous.map_id], key=lambda item: abs(item.scale - previous.scale))
            _, tx, ty = self._match_entry(closest, template)
            pose = self._refine(
                previous.map_id, fine_blurred, (closest.scale, 0.0, tx, 0.0, closest.scale, ty), ACCEPT_SCORE,
            )
            if pose is not None:
                return self._remember(fine, _stamp(pose, timestamp))

        preferred = previous.map_id if previous is not None else hint_map_id
        best: BigMapPose | None = None
        remaining_maps = list(self._coarse_entries)
        if preferred is not None and preferred in self._coarse_entries:
            best = self._refine_candidates(
                self._search_maps((preferred,), template), fine_blurred, best,
            )
            if best is not None and best.score >= TRACK_SCORE:
                return self._remember(fine, _stamp(best, timestamp))
            remaining_maps.remove(preferred)

        if remaining_maps:
            best = self._refine_candidates(
                self._search_maps(remaining_maps, template), fine_blurred, best,
            )
        if best is None:
            self._last_fine = None
            self._last_pose = None
            return None
        return self._remember(fine, _stamp(best, timestamp))

    def _refine_candidates(
        self,
        candidates: list[tuple[str, tuple[float, float, float, float, float, float]]],
        fine_blurred: MatLike,
        best: BigMapPose | None,
    ) -> BigMapPose | None:
        """按候选顺序精修，命中高分即提前结束。"""
        for map_id, matrix in candidates:
            pose = self._refine(map_id, fine_blurred, matrix, ACCEPT_SCORE)
            if pose is not None and (best is None or pose.score > best.score):
                best = pose
                if best.score >= TRACK_SCORE:
                    return best
        return best

    def _remember(self, fine: MatLike, pose: BigMapPose) -> BigMapPose:
        """缓存本帧结果，下一帧画面静止时跳过 ECC。"""
        self._last_fine = fine
        self._last_pose = pose
        return pose

    @staticmethod
    def _dark_map(gray: MatLike, factor: float) -> MatLike:
        """缩小后取暗色区域，去掉零星噪点。"""
        small = cv2.resize(gray, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
        dark = (small < DARK_THRESHOLD).astype(np.uint8)
        dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        return dark.astype(np.float32)

    @staticmethod
    def _match_entry(entry: _CoarseScaleEntry, template: _CoarseTemplate) -> tuple[float, float, float]:
        """用预计算的粗匹配数据找平移，返回（余弦相似度，画布到屏幕的 tx，ty）。"""
        th, tw = template.dark.shape
        overlap = cv2.matchTemplate(entry.padded, template.dark, cv2.TM_CCORR)
        score = overlap * entry.inv_sqrt_window * template.inv_sqrt_energy
        score[entry.window < MIN_SOLID_RATIO * template.energy] = 0
        _, best, _, loc = cv2.minMaxLoc(score)
        return float(best), -(loc[0] - tw) / COARSE_FACTOR, -(loc[1] - th) / COARSE_FACTOR

    def _search_maps(
        self, map_ids: Iterable[str], template: _CoarseTemplate,
    ) -> list[tuple[str, tuple[float, float, float, float, float, float]]]:
        """在指定地图的所有缩放比例上搜索，全局排序后返回得分最高的几个候选。"""
        candidates: list[tuple[float, str, float, float, float]] = []
        for map_id in map_ids:
            for entry in self._coarse_entries[map_id]:
                best, tx, ty = self._match_entry(entry, template)
                candidates.append((best, map_id, entry.scale, tx, ty))
        candidates.sort(key=lambda item: item[0], reverse=True)
        return [
            (map_id, (scale, 0.0, tx, 0.0, scale, ty))
            for _, map_id, scale, tx, ty in candidates[:SEARCH_CANDIDATES]
        ]

    def _refine(
        self,
        map_id: str,
        fine_blurred: MatLike,
        matrix: tuple[float, float, float, float, float, float],
        min_score: float,
        passes: int = ECC_PASSES,
    ) -> BigMapPose | None:
        """用 ECC 把初值精修到亚像素；跑偏或相关系数不够 ``min_score`` 时返回 None。

        模板是缩小后的底图，输入是模糊后的大地图暗区，所以 ECC 的变换直接就是画布到屏幕。
        界面面板用输入掩码排除。
        """
        a, b, tx, c, d, ty = matrix
        # 屏幕、画布都缩小到 FINE_FACTOR，线性部分不变，平移跟着屏幕缩小
        warp = np.array([[a, b, tx * FINE_FACTOR], [c, d, ty * FINE_FACTOR]], np.float32)
        criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, ECC_ITERATIONS, ECC_EPSILON)
        score = -1.0
        for _ in range(passes):
            try:
                new_score, warp = cv2.findTransformECC(
                    self._fine_canvas[map_id], fine_blurred, warp, cv2.MOTION_AFFINE, criteria,
                    self._fine_valid, 5,
                )
            except cv2.error:
                return None
            improved = new_score - score
            score = float(new_score)
            if improved < 1e-3:
                break
        if score < min_score:
            return None
        a, b, tx, c, d, ty = (float(v) for v in warp.reshape(-1))
        col_x = (a * a + c * c) ** 0.5
        col_y = (b * b + d * d) ** 0.5
        if col_x <= 0 or col_y <= 0 or max(col_x / col_y, col_y / col_x) > MAX_SKEW:
            return None
        scale = (abs(a * d - b * c)) ** 0.5
        if not SCALE_MIN * 0.8 <= scale <= SCALE_MAX * 1.2:
            return None
        return BigMapPose(
            map_id, (a, b, tx / FINE_FACTOR, c, d, ty / FINE_FACTOR), float(score),
        )


def _stamp(pose: BigMapPose, timestamp: float) -> BigMapPose:
    """把截图时刻写进结果。"""
    return BigMapPose(pose.map_id, pose.matrix, pose.score, timestamp)
