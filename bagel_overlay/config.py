from __future__ import annotations

from dataclasses import dataclass

from one_dragon.base.operation.application.application_config import ApplicationConfig

from .const import APP_ID
from .duke_data import DEFAULT_KINDS, KIND_STYLES


@dataclass(frozen=True)
class RadarSettings:
    """标注显示参数的只读快照，线程和窗口之间传递用。"""

    opacity: int
    """标注整体不透明度，百分比。"""

    kinds: frozenset[str]
    """显示的点位类型。"""

    hide_from_capture: bool
    """是否把浮层排除在截图之外。"""

    footprint_enabled: bool
    """是否记录足迹，把走近过的点位变淡。"""

    footprint_radius: int
    """与点位的距离不超过它（贝果画布像素）才算走近过。"""

    footprint_opacity: int
    """走近过的点位相对正常点位的不透明度，百分比。"""

    big_map_enabled: bool
    """是否在局内大地图上标注点位。"""


class BagelOverlayConfig(ApplicationConfig):
    """标注外观与筛选设置；按账号、应用组隔离，即时保存。"""

    def __init__(self, instance_idx: int, group_id: str) -> None:
        """加载当前账号和应用组的配置。"""
        super().__init__(APP_ID, instance_idx, group_id)

    def _get_int(self, key: str, default: int, minimum: int, maximum: int) -> int:
        """读整数配置并限制范围，坏值按默认处理。"""
        value = self.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int):
            return default
        return max(minimum, min(maximum, value))

    @property
    def radar_opacity(self) -> int:
        """标注整体不透明度，百分比。"""
        return self._get_int('radar_opacity', 100, 20, 100)

    @property
    def show_kinds(self) -> list[str]:
        """显示的点位类型，只保留已知类型。"""
        value = self.get('show_kinds', DEFAULT_KINDS)
        if not isinstance(value, list):
            return list(DEFAULT_KINDS)
        return [kind for kind in value if kind in KIND_STYLES]

    @property
    def hide_from_capture(self) -> bool:
        """是否把浮层排除在截图之外，默认关闭。"""
        return self.get('hide_from_capture', False) is True

    @property
    def footprint_enabled(self) -> bool:
        """是否记录足迹，默认开启。"""
        return self.get('footprint_enabled', True) is not False

    @property
    def footprint_radius(self) -> int:
        """足迹判定距离，贝果画布像素。"""
        return self._get_int('footprint_radius', 8, 3, 20)

    @property
    def footprint_opacity(self) -> int:
        """走近过的点位相对正常点位的不透明度，百分比。"""
        return self._get_int('footprint_opacity', 30, 5, 100)

    @property
    def big_map_enabled(self) -> bool:
        """是否在局内大地图上标注点位，默认开启。"""
        return self.get('big_map_enabled', True) is not False

    def to_settings(self) -> RadarSettings:
        """生成当前设置的快照。"""
        return RadarSettings(
            opacity=self.radar_opacity,
            kinds=frozenset(self.show_kinds),
            hide_from_capture=self.hide_from_capture,
            footprint_enabled=self.footprint_enabled,
            footprint_radius=self.footprint_radius,
            footprint_opacity=self.footprint_opacity,
            big_map_enabled=self.big_map_enabled,
        )
