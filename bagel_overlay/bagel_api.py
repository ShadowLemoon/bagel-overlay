"""对贝果插件定位能力的薄封装。

贝果是独立插件，插件系统没有依赖声明：贝果被发现并启用后它的包才可导入，
所以只在真正用到时才导入，并把「没装」收口成一个 ImportError，由调用方提示用户。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from one_dragon.base.screen.screen_loader import ScreenContext


@dataclass(frozen=True)
class BagelApi:
    """本插件用到的贝果能力。"""

    minimap_area: tuple[str, str]
    """小地图区域：(画面名, 区域名)。"""

    ensure_screens: Callable[[ScreenContext], bool]
    """确保贝果的画面定义已注入。"""

    load_map_locators: Callable[[], list]
    """加载全部地图分层的定位器。"""

    multi_map_locator: Callable[[list], object]
    """用分层定位器列表创建多层定位器，其 ``locate(小地图)`` 返回 (层, 评分, 画布坐标) 或 None。"""


def load_bagel_api() -> BagelApi:
    """导入贝果插件的定位能力。

    Returns:
        可直接调用的贝果能力。

    Raises:
        ImportError: 贝果插件没有安装或没有启用。
    """
    from bagel.route.route_recorder import MINIMAP_AREA
    from bagel.screens import ensure_screens
    from bagel.vision.map_locator import MultiMapLocator, load_map_locators

    return BagelApi(
        minimap_area=MINIMAP_AREA,
        ensure_screens=ensure_screens,
        load_map_locators=load_map_locators,
        multi_map_locator=MultiMapLocator,
    )
