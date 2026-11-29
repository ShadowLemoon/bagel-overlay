"""雷达管理器：统一管理定位线程、浮层窗口和点位数据，设置页与应用都通过它控制。"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import requests
from PySide6.QtCore import QCoreApplication, QObject, Qt, Signal

from one_dragon.utils.log_utils import log

from .bagel_api import load_bagel_api
from .bigmap_window import BigMapWindow
from .const import APP_ID
from .duke_data import (
    DUKE_MAPS,
    DukeMap,
    TreasurePoint,
    cache_updated_at,
    download_points,
    load_cached_points,
)
from .radar_thread import RadarTrackThread
from .radar_window import RadarWindow

if TYPE_CHECKING:
    from pathlib import Path

    from zzz_od.context.zzz_context import ZContext

    from .config import BagelOverlayConfig

THREAD_STOP_WAIT_MS: int = 3000


class RadarManager(QObject):
    """雷达的唯一入口。

    Qt 对象只能在主线程使用：设置页直接调用；应用运行在工作线程里，
    通过 ``request_start`` 信号转到主线程。
    """

    running_changed = Signal(bool)
    """雷达是否在运行。"""

    status_changed = Signal(str)
    """状态文案。"""

    data_changed = Signal(str)
    """点位数据刷新结束，参数是结果说明。"""

    request_start = Signal(object)
    """从任意线程请求启动，参数是 ``BagelOverlayConfig``。"""

    _refresh_done = Signal(list)

    def __init__(self, ctx: ZContext) -> None:
        """
        Args:
            ctx: 运行上下文。
        """
        super().__init__()
        main_thread = QCoreApplication.instance().thread()
        if self.thread() is not main_thread:
            self.moveToThread(main_thread)

        self._ctx: ZContext = ctx
        self._points: dict[str, list[TreasurePoint]] = {}
        self._window: RadarWindow | None = None
        self._big_map_window: BigMapWindow | None = None
        self._thread: RadarTrackThread | None = None
        self._running: bool = False
        self._refreshing: bool = False
        self._status: str = '雷达未启动'

        self.request_start.connect(self.start, Qt.ConnectionType.QueuedConnection)
        self._refresh_done.connect(
            self._on_refresh_done, Qt.ConnectionType.QueuedConnection
        )
        QCoreApplication.instance().aboutToQuit.connect(self.stop)

    @property
    def is_running(self) -> bool:
        """雷达是否在运行。"""
        return self._running

    @property
    def is_refreshing(self) -> bool:
        """是否正在拉取点位数据。"""
        return self._refreshing

    @property
    def status(self) -> str:
        """最近一次状态文案。"""
        return self._status

    @property
    def data_dir(self) -> Path:
        """点位缓存目录。"""
        return self._ctx.get_plugin_data_dir(APP_ID)

    def data_summary(self) -> str:
        """缓存里各地图点位数量和更新时间，给设置页显示。"""
        parts: list[str] = []
        for duke_map in DUKE_MAPS:
            updated = cache_updated_at(self.data_dir, duke_map)
            if updated is None:
                parts.append(f'{duke_map.name}：无缓存')
                continue
            count = len(self._read_cache(duke_map))
            parts.append(
                f'{duke_map.name}：{count} 个点，更新于 {updated:%Y-%m-%d %H:%M}'
            )
        return '；'.join(parts)

    def start(self, config: BagelOverlayConfig) -> None:
        """启动雷达；已经在运行时只刷新设置。必须在主线程调用。"""
        if self._running:
            self.apply_settings(config)
            return
        try:
            api = load_bagel_api()
        except ImportError:
            log.error('导入贝果插件失败', exc_info=True)
            self._set_status('未找到贝果插件，请先安装并启用贝果插件')
            return

        # 贝果的画面定义是它自己注入的，可能被其他插件重载冲掉，用前先确认
        api.ensure_screens(self._ctx.screen_loader)
        area = self._ctx.screen_loader.get_area(*api.minimap_area)
        if area is None:
            self._set_status('缺少贝果的小地图区域定义，请确认贝果插件已启用')
            return
        self._reload_points()

        self._window = RadarWindow(self._ctx, config.to_settings(), area.pc_rect)
        self._window.set_points(self._points)
        self._big_map_window = BigMapWindow(self._ctx, config.to_settings(), self._window.footprints)
        self._big_map_window.set_points(self._points)
        self._thread = RadarTrackThread(self._ctx, api, config.big_map_enabled, self)
        self._thread.frame_ready.connect(self._window.set_frame)
        self._thread.big_map_ready.connect(self._big_map_window.set_pose)
        self._thread.big_map_open_changed.connect(self._window.set_big_map_open)
        self._thread.status_changed.connect(self._on_thread_status)
        self._thread.start()
        self._window.start()
        self._big_map_window.start()

        self._running = True
        self.running_changed.emit(True)
        self._on_thread_status('雷达已启动，正在加载贝果地图')

    def stop(self) -> None:
        """停止雷达并释放窗口和线程。必须在主线程调用。"""
        if not self._running:
            return
        self._running = False
        if self._thread is not None:
            self._thread.stop()
            self._thread.wait(THREAD_STOP_WAIT_MS)
            self._thread.deleteLater()
            self._thread = None
        for window in (self._window, self._big_map_window):
            if window is not None:
                window.stop()
                window.deleteLater()
        self._window = None
        self._big_map_window = None
        self._set_status('雷达未启动')
        self.running_changed.emit(False)

    def apply_settings(self, config: BagelOverlayConfig) -> None:
        """把设置推给正在运行的浮层和线程。"""
        settings = config.to_settings()
        if self._window is not None:
            self._window.apply_settings(settings)
        if self._big_map_window is not None:
            self._big_map_window.apply_settings(settings)
        if self._thread is not None:
            self._thread.set_big_map_enabled(settings.big_map_enabled)

    def set_preview(self, preview: bool) -> None:
        """预览模式：没定位时也画出小地图范围的轮廓，方便确认标注和小地图是否对齐。"""
        if self._window is not None:
            self._window.set_preview(preview)

    def clear_footprints(self) -> None:
        """清空足迹；雷达没运行时本来就没有足迹。"""
        if self._window is not None:
            self._window.clear_footprints()

    def refresh_data(self) -> None:
        """后台拉取全部地图的点位；结果通过 ``data_changed`` 通知。"""
        if self._refreshing:
            return
        self._refreshing = True
        env = self._ctx.env_config
        proxy: str | None = None
        if env.is_personal_proxy and env.personal_proxy:
            proxy = env.personal_proxy
            if '://' not in proxy:
                proxy = f'http://{proxy}'
        threading.Thread(
            target=self._download_all,
            args=(self.data_dir, proxy),
            name='bagel-overlay-refresh',
            daemon=True,
        ).start()

    def _download_all(self, data_dir: Path, proxy: str | None) -> None:
        """工作线程：逐张地图拉取，失败的保留旧缓存。"""
        failures: list[str] = []
        for duke_map in DUKE_MAPS:
            try:
                download_points(data_dir, duke_map, proxy)
            except (requests.RequestException, ValueError) as error:
                log.error(f'拉取{duke_map.name}点位失败', exc_info=True)
                failures.append(f'{duke_map.name}：{error}')
        self._refresh_done.emit(failures)

    def _on_refresh_done(self, failures: list[str]) -> None:
        """主线程：重新读缓存并通知界面。"""
        self._refreshing = False
        self._reload_points()
        if self._window is not None:
            self._window.set_points(self._points)
        if self._big_map_window is not None:
            self._big_map_window.set_points(self._points)
            self.data_changed.emit('部分地图拉取失败，已保留旧缓存：' + '；'.join(failures))
        else:
            self.data_changed.emit('点位数据已更新')

    def _read_cache(self, duke_map: DukeMap) -> list[TreasurePoint]:
        """读一张地图的缓存；文件损坏时按没有缓存处理。"""
        try:
            return load_cached_points(self.data_dir, duke_map)
        except (OSError, ValueError):
            log.error(f'读取{duke_map.name}点位缓存失败', exc_info=True)
            return []

    def _reload_points(self) -> None:
        """从缓存重新读入所有地图的点位。"""
        self._points = {
            duke_map.bagel_map_id: self._read_cache(duke_map)
            for duke_map in DUKE_MAPS
        }

    def _on_thread_status(self, text: str) -> None:
        """线程状态原样展示；没有点位数据时补一句提醒，免得雷达上什么都没有却不知道原因。"""
        has_points = any(self._points.values())
        self._set_status(text if has_points else f'{text}；没有点位数据，请先刷新点位数据')

    def _set_status(self, text: str) -> None:
        """记录并通知状态变化。"""
        if text != self._status:
            self._status = text
            self.status_changed.emit(text)


_manager: RadarManager | None = None
_manager_lock: threading.Lock = threading.Lock()


def get_radar_manager(ctx: ZContext) -> RadarManager:
    """取全局唯一的雷达管理器，首次调用时创建（任意线程均可）。"""
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = RadarManager(ctx)
        return _manager
