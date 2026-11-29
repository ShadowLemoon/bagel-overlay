from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.operation_node import operation_node
from zzz_od.application.zzz_application import ZApplication

from . import const
from .radar_manager import get_radar_manager

if TYPE_CHECKING:
    from one_dragon.base.operation.operation_round_result import OperationRoundResult
    from zzz_od.context.zzz_context import ZContext

    from .config import BagelOverlayConfig


class BagelOverlayApp(ZApplication):
    """启动宝箱雷达浮层后立即结束，雷达继续在后台运行，在设置页关闭。"""

    def __init__(self, ctx: ZContext, config: BagelOverlayConfig) -> None:
        """注入对应账号、应用组的雷达设置。"""
        super().__init__(
            ctx,
            app_id=const.APP_ID,
            op_name=const.APP_NAME,
            need_check_game_win=False,
        )
        self.config: BagelOverlayConfig = config

    @operation_node(
        name='启动宝箱雷达', is_start_node=True, screenshot_before_round=False,
    )
    def start_radar(self) -> OperationRoundResult:
        """应用在工作线程里运行，Qt 对象只能由主线程创建，所以只发请求。"""
        get_radar_manager(self.ctx).request_start.emit(self.config)
        return self.round_success('已请求启动宝箱雷达')
