from __future__ import annotations

from typing import TYPE_CHECKING

from one_dragon.base.operation.application.application_factory import ApplicationFactory

from . import const
from .app import BagelOverlayApp
from .config import BagelOverlayConfig

if TYPE_CHECKING:
    from zzz_od.context.zzz_context import ZContext


class BagelOverlayFactory(ApplicationFactory):
    """由插件发现机制注册；不进一条龙默认应用组，在设置页开关雷达。"""

    def __init__(self, ctx: ZContext) -> None:
        """保存上下文，实例配置由工厂缓存管理。"""
        super().__init__(const)
        self.ctx: ZContext = ctx

    def create_application(self, instance_idx: int, group_id: str) -> BagelOverlayApp:
        """使用调用者指定的账号和应用组。"""
        return BagelOverlayApp(self.ctx, self.get_config(instance_idx, group_id))

    def create_config(self, instance_idx: int, group_id: str) -> BagelOverlayConfig:
        """创建雷达设置。"""
        return BagelOverlayConfig(instance_idx, group_id)
