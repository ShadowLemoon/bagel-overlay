"""DUKE 宝箱点位：拉取、缓存，并换算到贝果小地图的全局画布坐标。

点位来自 https://dukezzz.com/ （原图作者 @KELZERO，DUKE 整理转录），运行时拉取到
本机缓存，不随插件分发。DUKE 给的是原图归一化坐标，换算分三步：

1. 归一化坐标 × 配准所用原图尺寸，得到原图像素；
2. 用 DUKE 公开的配准仿射，把原图像素反算成游戏世界 X/Z；
3. 用贝果出生点与 DUKE 出生候选点做最小二乘得到的缩放平移，把世界 X/Z 换成贝果画布坐标。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import requests

DUKE_SITE: str = 'https://dukezzz.com'
FETCH_TIMEOUT: float = 15.0
RANDOM_STATUS: str = 'random_source'
"""DUKE 点位 ``status`` 里表示「原图明确有问号随机标记」的取值。"""


@dataclass(frozen=True)
class KindStyle:
    """一类点位的显示方式。"""

    label: str
    color: str
    shape: str
    """标记形状，见 ``markers.marker_path``；颜色相近的类型靠形状区分。"""

    default_on: bool


KIND_STYLES: dict[str, KindStyle] = {
    'electronic': KindStyle('电子保险箱', '#3FA9FF', 'diamond', True),
    'mechanical': KindStyle('机械保险箱', '#FFD400', 'square', True),
    'gear': KindStyle('武备箱', '#FF5A4D', 'triangle', True),
    'briefcase': KindStyle('公文包', '#FF6AD5', 'circle', True),
    'medical': KindStyle('医疗箱', '#4CE08A', 'cross', False),
    'trash': KindStyle('垃圾桶', '#B8B8B8', 'ring', False),
    'keyroom': KindStyle('门禁房', '#B77CFF', 'hexagon', False),
    'portal': KindStyle('传送门', '#3DE0D0', 'star', False),
    'enemy': KindStyle('敌人', '#FF4D4D', 'x', False),
}
"""DUKE 点位类型 → 显示方式。未收录的类型不显示。"""

DEFAULT_KINDS: list[str] = [kind for kind, style in KIND_STYLES.items() if style.default_on]


@dataclass(frozen=True)
class DukeMap:
    """一张 DUKE 地图的数据文件与坐标配准。"""

    key: str
    """DUKE 数据文件名前缀，对应 ``{key}-data.json``。"""

    name: str
    """显示名。"""

    bagel_map_id: str
    """贝果定位器里的地图标识。"""

    image_size: tuple[int, int]
    """配准所用原图的宽高（像素）。"""

    world_to_image: tuple[tuple[float, float, float], tuple[float, float, float]]
    """世界 (X, Z) → 原图像素 (u, v) 的仿射，按行 ``(a, b, t)``：``u = a·X + b·Z + t``。"""

    world_to_canvas: tuple[float, float, float, float]
    """世界 (X, Z) → 贝果画布 (x, y) 的缩放平移 ``(sx, tx, sz, tz)``。"""

    @property
    def url(self) -> str:
        """DUKE 点位数据地址。"""
        return f'{DUKE_SITE}/{self.key}-data.json'

    def normalized_to_canvas(self, normalized: np.ndarray) -> np.ndarray:
        """把 DUKE 的归一化坐标换成贝果画布坐标。

        Args:
            normalized: 形状 (N, 2) 的归一化坐标。

        Returns:
            形状 (N, 2) 的贝果画布坐标。
        """
        image_xy = normalized * np.array(self.image_size, dtype=float)
        matrix = np.array([row[:2] for row in self.world_to_image], dtype=float)
        offset = np.array([row[2] for row in self.world_to_image], dtype=float)
        world = np.linalg.solve(matrix, (image_xy - offset).T).T
        sx, tx, sz, tz = self.world_to_canvas
        return np.column_stack((sx * world[:, 0] + tx, sz * world[:, 1] + tz))


DUKE_MAPS: tuple[DukeMap, ...] = (
    DukeMap(
        key='janus',
        name='雅努斯幻境',
        bagel_map_id='雅努斯幻境',
        image_size=(1500, 1512),
        world_to_image=(
            (-2.1167685759379835, -0.02489785362324428, 884.9193273801764),
            (0.005920175279045361, 2.126554214922346, 507.9738792467287),
        ),
        world_to_canvas=(-2.4081, 550.7, 2.4081, 511.1),
    ),
    DukeMap(
        key='suburbs',
        name='城郊幻境',
        bagel_map_id='城郊幻境',
        image_size=(1675, 1323),
        world_to_image=(
            (-2.6063301098316622, 0.03294800223918346, 779.6598982797223),
            (-0.01100160131403886, 2.617877588709577, 762.8942973589567),
        ),
        world_to_canvas=(-2.4049, 605.1, 2.4049, 531.9),
    ),
)
"""支持的地图。城郊的 DUKE 配准只是估计值，个别区域偏差可达数十像素。"""


@dataclass(frozen=True)
class TreasurePoint:
    """一个已换算到贝果画布坐标的点位。"""

    point_id: str
    kind: str
    label: str
    x: float
    y: float
    random_spawn: bool = False
    """DUKE 原图把它标成随机（带问号）的点位；其余（固定、未知、有前置条件）都当固定。"""


def parse_points(duke_map: DukeMap, data: dict) -> list[TreasurePoint]:
    """把 DUKE 数据文件的内容解析成画布坐标点位。

    Args:
        duke_map: 数据所属地图。
        data: DUKE 数据文件解析后的内容。

    Returns:
        点位列表；没有可用点位时为空列表。

    Raises:
        ValueError: 数据里没有 ``points`` 列表。
    """
    all_points = data.get('points') if isinstance(data, dict) else None
    if not isinstance(all_points, list):
        raise ValueError(f'{duke_map.name}的数据格式不对，缺少 points 列表')
    raw_points = [
        point for point in all_points
        if isinstance(point, dict)
        and point.get('type') in KIND_STYLES
        and 'x' in point
        and 'y' in point
    ]
    if not raw_points:
        return []
    normalized = np.array([[point['x'], point['y']] for point in raw_points], dtype=float)
    canvas = duke_map.normalized_to_canvas(normalized)
    return [
        TreasurePoint(
            point_id=str(point.get('id', '')),
            kind=point['type'],
            label=str(point.get('label', '')),
            x=float(x),
            y=float(y),
            random_spawn=point.get('status') == RANDOM_STATUS,
        )
        for point, (x, y) in zip(raw_points, canvas, strict=True)
    ]


def cache_file(data_dir: Path, duke_map: DukeMap) -> Path:
    """本机缓存文件路径。"""
    return data_dir / f'{duke_map.key}-data.json'


def load_cached_points(data_dir: Path, duke_map: DukeMap) -> list[TreasurePoint]:
    """读缓存；没有缓存时返回空列表。"""
    file = cache_file(data_dir, duke_map)
    if not file.is_file():
        return []
    return parse_points(duke_map, json.loads(file.read_text(encoding='utf-8')))


def cache_updated_at(data_dir: Path, duke_map: DukeMap) -> datetime | None:
    """缓存文件的更新时间；没有缓存时为 None。"""
    file = cache_file(data_dir, duke_map)
    if not file.is_file():
        return None
    return datetime.fromtimestamp(file.stat().st_mtime)


def download_points(
    data_dir: Path, duke_map: DukeMap, proxy: str | None = None,
) -> list[TreasurePoint]:
    """从 DUKE 拉取最新点位并覆盖缓存。

    先解析再写文件，拉到坏数据时不会冲掉旧缓存。

    Args:
        data_dir: 缓存目录。
        duke_map: 要拉取的地图。
        proxy: 代理地址，None 表示不额外指定。

    Returns:
        解析后的点位列表。

    Raises:
        requests.RequestException: 网络失败。
        ValueError: 拉到的数据里没有可用点位。
    """
    proxies = {'http': proxy, 'https': proxy} if proxy else None
    response = requests.get(duke_map.url, timeout=FETCH_TIMEOUT, proxies=proxies)
    response.raise_for_status()
    data = response.json()
    points = parse_points(duke_map, data)
    if not points:
        raise ValueError(f'{duke_map.name}的点位数据为空')

    data_dir.mkdir(parents=True, exist_ok=True)
    file = cache_file(data_dir, duke_map)
    temp_file = file.with_suffix('.tmp')
    temp_file.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    temp_file.replace(file)
    return points
