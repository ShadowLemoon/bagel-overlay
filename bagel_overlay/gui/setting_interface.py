from __future__ import annotations

from typing import TYPE_CHECKING

from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    FluentIcon,
    InfoBarIcon,
    StrongBodyLabel,
)

from one_dragon.base.config.config_item import ConfigItem
from one_dragon_qt.services.app_setting.app_setting_provider import GroupIdMixin
from one_dragon_qt.utils.config_utils import get_prop_adapter
from one_dragon_qt.widgets.column import Column
from one_dragon_qt.widgets.setting_card.multi_selection_combo_box_setting_card import (
    MultiSelectionComboBoxSettingCard,
)
from one_dragon_qt.widgets.setting_card.push_setting_card import PushSettingCard
from one_dragon_qt.widgets.setting_card.spin_box_setting_card import SpinBoxSettingCard
from one_dragon_qt.widgets.setting_card.switch_setting_card import SwitchSettingCard
from one_dragon_qt.widgets.vertical_scroll_interface import VerticalScrollInterface

from ..config import BagelOverlayConfig
from ..const import APP_ID
from ..duke_data import KIND_STYLES
from ..radar_manager import RadarManager, get_radar_manager
from .legend_panel import LegendPanel

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from zzz_od.context.zzz_context import ZContext

DATA_NOTE: str = (
    '点位数据来自 DUKE（https://dukezzz.com/），原图与标点作者 @KELZERO。'
    '点位运行时拉取并缓存在本机，离线时使用缓存。\n'
    '精度说明：雅努斯幻境换算较准，误差一般在几个到十几个地图像素；'
    '城郊幻境的地图配准只是估计值，部分区域偏差可能较大。'
    'DUKE 的点位没有高度和楼层信息，小地图上的点只表示平面位置。'
)


class BagelOverlaySettingInterface(VerticalScrollInterface, GroupIdMixin):
    """宝箱雷达设置页：开关、大地图标注、不透明度、防截图、点位类型、足迹和数据刷新。"""

    def __init__(self, ctx: ZContext, parent: QWidget | None = None) -> None:
        """复用主窗口导航与滚动容器。"""
        super().__init__(
            content_widget=None,
            object_name='bagel_overlay_setting_interface',
            nav_text_cn='贝果宝箱雷达设置',
            parent=parent,
        )
        self.ctx: ZContext = ctx
        self.config: BagelOverlayConfig | None = None
        self.manager: RadarManager = get_radar_manager(ctx)

    def get_content_widget(self) -> QWidget:
        """按「开关 → 外观 → 点位 → 足迹 → 说明」排列设置项。"""
        column = Column(spacing=8)

        self.run_switch = SwitchSettingCard(
            icon=FluentIcon.PLAY,
            title='启用宝箱雷达',
            content='把宝箱位置直接标在游戏小地图上，需要先安装并启用贝果插件',
            parent=column,
        )
        self.run_switch.value_changed.connect(self._on_run_toggled)
        column.add_widget(self.run_switch)

        self.status_label = CaptionLabel('', column)
        self.status_label.setWordWrap(True)
        column.add_widget(self.status_label)

        self.preview_switch = SwitchSettingCard(
            icon=FluentIcon.VIEW,
            title='预览模式',
            content='没定位到玩家时也画出小地图范围的虚线圈，用来确认标注与游戏小地图是否对齐；不会保存',
            parent=column,
        )
        self.preview_switch.value_changed.connect(self.manager.set_preview)
        column.add_widget(self.preview_switch)

        self.big_map_switch = SwitchSettingCard(
            icon=FluentIcon.GLOBE,
            title='大地图标注',
            content='打开局内大地图时，把宝箱点位也标在大地图上；每次打开要几百毫秒才能对齐',
            parent=column,
        )
        self.big_map_switch.value_changed.connect(self._apply_settings)
        column.add_widget(self.big_map_switch)

        self.opacity_card = SpinBoxSettingCard(
            icon=FluentIcon.BRIGHTNESS,
            title='不透明度',
            content='宝箱点的不透明度，百分比',
            step=5, minimum=20, maximum=100,
            parent=column,
        )
        self.opacity_card.value_changed.connect(self._apply_settings)
        column.add_widget(self.opacity_card)

        self.capture_switch = SwitchSettingCard(
            icon=FluentIcon.CAMERA,
            title='防截图',
            content='防止 BitBlt 等前台截图方式受到影响',
            parent=column,
        )
        self.capture_switch.value_changed.connect(self._apply_settings)
        column.add_widget(self.capture_switch)

        self.kinds_card = MultiSelectionComboBoxSettingCard(
            icon=FluentIcon.TAG,
            title='显示的点位类型',
            content='只显示选中的类型，形状和颜色见下方图例',
            options_list=[
                ConfigItem(style.label, kind) for kind, style in KIND_STYLES.items()
            ],
            parent=column,
        )
        self.kinds_card.value_changed.connect(self._on_kinds_changed)
        column.add_widget(self.kinds_card)

        legend_title = StrongBodyLabel('图例', column)
        column.add_widget(legend_title)
        legend_hint = CaptionLabel(
            '颜色不好分时看形状；白边是实线表示固定刷新，虚线表示概率刷新'
            '（DUKE 原图里标了问号的随机点位）。固定刷新只是原图没标随机，不是实测必刷。',
            column,
        )
        legend_hint.setWordWrap(True)
        column.add_widget(legend_hint)
        column.add_widget(LegendPanel(parent=column))

        footprint_title = StrongBodyLabel('足迹', column)
        column.add_widget(footprint_title)
        footprint_hint = CaptionLabel(
            '靠近点位前后各约 1 秒内定位连续、没有坐标跳变，才算走近过，所以会晚约 1 秒变淡。'
            'DUKE 点位本身有误差，走到箱子旁却没变淡时，可适当加大判定距离。',
            column,
        )
        footprint_hint.setWordWrap(True)
        column.add_widget(footprint_hint)

        self.footprint_switch = SwitchSettingCard(
            icon=FluentIcon.HISTORY,
            title='记录足迹',
            content='走近过的宝箱点位自动变淡，一眼看出哪些已经去过',
            parent=column,
        )
        self.footprint_switch.value_changed.connect(self._apply_settings)
        column.add_widget(self.footprint_switch)

        self.footprint_radius_card = SpinBoxSettingCard(
            icon=FluentIcon.PIN,
            title='判定距离',
            content='与点位的距离不超过它才算走近过，单位：地图像素',
            step=1, minimum=3, maximum=20,
            parent=column,
        )
        self.footprint_radius_card.value_changed.connect(self._apply_settings)
        column.add_widget(self.footprint_radius_card)

        self.footprint_opacity_card = SpinBoxSettingCard(
            icon=FluentIcon.BRIGHTNESS,
            title='已走过点位的不透明度',
            content='相对正常点位的百分比，越小越淡',
            step=5, minimum=5, maximum=100,
            parent=column,
        )
        self.footprint_opacity_card.value_changed.connect(self._apply_settings)
        column.add_widget(self.footprint_opacity_card)

        self.footprint_clear_card = PushSettingCard(
            icon=FluentIcon.BROOM,
            title='清除足迹',
            text='清除',
            content='换局（长时间没定位或出生点变了）会自动清除，也可手动清除',
            parent=column,
        )
        self.footprint_clear_card.clicked.connect(self.manager.clear_footprints)
        column.add_widget(self.footprint_clear_card)

        self.refresh_card = PushSettingCard(
            icon=FluentIcon.SYNC,
            title='点位数据',
            text='刷新',
            content='',
            parent=column,
        )
        self.refresh_card.clicked.connect(self._on_refresh_clicked)
        column.add_widget(self.refresh_card)

        note = BodyLabel(DATA_NOTE, column)
        note.setWordWrap(True)
        column.add_widget(note)
        column.add_stretch(1)

        self.manager.running_changed.connect(self._sync_running)
        self.manager.status_changed.connect(self.status_label.setText)
        self.manager.data_changed.connect(self._on_data_changed)
        return column

    def on_interface_shown(self) -> None:
        """进入页面后绑定当前账号和应用组，并同步运行状态。"""
        super().on_interface_shown()
        self.config = self.ctx.run_context.get_config(
            app_id=APP_ID,
            instance_idx=self.ctx.current_instance_idx,
            group_id=self.group_id,
        )
        self.opacity_card.init_with_adapter(get_prop_adapter(self.config, 'radar_opacity'))
        self.big_map_switch.init_with_adapter(get_prop_adapter(self.config, 'big_map_enabled'))
        self.capture_switch.init_with_adapter(get_prop_adapter(self.config, 'hide_from_capture'))
        self.footprint_switch.init_with_adapter(get_prop_adapter(self.config, 'footprint_enabled'))
        self.footprint_radius_card.init_with_adapter(
            get_prop_adapter(self.config, 'footprint_radius')
        )
        self.footprint_opacity_card.init_with_adapter(
            get_prop_adapter(self.config, 'footprint_opacity')
        )
        self._sync_footprint_cards()
        # 多选卡片继承的 SettingCard 自带 setValue，适配器的统一赋值会误调它，所以手动读写
        self.kinds_card.set_value(self.config.show_kinds, emit_signal=False)
        self._sync_running(self.manager.is_running)
        self.status_label.setText(self.manager.status)
        self.refresh_card.setContent(self.manager.data_summary())

    def _sync_running(self, running: bool) -> None:
        """开关跟随雷达实际运行状态，预览模式随雷达关闭而复位。"""
        self.run_switch.setValue(running, emit_signal=False)
        if not running:
            self.preview_switch.setValue(False, emit_signal=False)
        self.preview_switch.setEnabled(running)

    def _on_run_toggled(self, checked: bool) -> None:
        """开关雷达；启动失败（如没装贝果）时开关会被拨回去。"""
        if self.config is None:
            return
        if checked:
            self.manager.start(self.config)
        else:
            self.manager.stop()
        self._sync_running(self.manager.is_running)

    def _on_kinds_changed(self, kinds: list[str]) -> None:
        """保存选中的点位类型并推给正在运行的雷达。"""
        if self.config is None:
            return
        self.config.update('show_kinds', kinds)
        self.manager.apply_settings(self.config)

    def _apply_settings(self, *_args: object) -> None:
        """设置变化后推给正在运行的雷达。"""
        if self.config is not None:
            self._sync_footprint_cards()
            self.manager.apply_settings(self.config)

    def _sync_footprint_cards(self) -> None:
        """足迹关闭时，它的细项没有意义，置灰。"""
        enabled = self.config is not None and self.config.footprint_enabled
        self.footprint_radius_card.setEnabled(enabled)
        self.footprint_opacity_card.setEnabled(enabled)
        self.footprint_clear_card.setEnabled(enabled)

    def _on_refresh_clicked(self) -> None:
        """后台拉取点位数据，期间禁用按钮。"""
        if self.manager.is_refreshing:
            return
        self.refresh_card.button.setEnabled(False)
        self.status_label.setText('正在从 DUKE 拉取点位数据…')
        self.manager.refresh_data()

    def _on_data_changed(self, message: str) -> None:
        """拉取结束：恢复按钮、更新缓存概况并提示结果。"""
        self.refresh_card.button.setEnabled(True)
        self.refresh_card.setContent(self.manager.data_summary())
        self.status_label.setText(message)
        self.show_info_bar('点位数据', message, icon=InfoBarIcon.INFORMATION, duration=3000)
