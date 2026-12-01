"""气象观测领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

气象读数带河段和观测窗口：迟到读数到达时按“河段 + 观测窗口”核对补测交班，
只结束对应那一段的交班；已领办的交班不自动结束，改为提示现场确认。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.weather_makeup import (
    WeatherMakeupService,
    normalize_section,
    normalize_window,
    now_text,
)
from app.store import store


class WeatherService(BaseModuleService):
    MODULE = "weather"
    ENTITY = "气象记录"
    OPERATION_TERM = "登记气象"
    ACTION_HOLD = None
    LIST_FIELDS = ["观测时间", "气温", "风速", "降雨量", "河段", "观测窗口",
                   "实际报送人", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["观测时间", "气温", "风速"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记气象": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    # 旧客户端只传“观测时间/负责人”，按河段、时段和报送人补齐。
    FIELD_ALIASES = {"时段": "观测窗口"}

    def get_makeup_service(self) -> WeatherMakeupService:
        return WeatherMakeupService()

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        values = dict(values)
        self._fill_observation_context(values)
        with store.edit(self.MODULE):
            entry, missing = self._create_entry(values)
            if entry:
                self._settle_makeups(entry, values)
            return entry, missing

    @staticmethod
    def _fill_observation_context(values: dict[str, Any]) -> None:
        section = normalize_section(values.get("河段"))
        if section:
            values["河段"] = section
        reporter = str(values.get("实际报送人") or values.get("负责人") or "").strip()
        if reporter:
            values["实际报送人"] = reporter
        window = normalize_window(values.get("观测窗口"))
        observed = str(values.get("观测时间") or "").strip()
        if not window and observed and section:
            # 没有显式窗口时，用观测日期 + 报送时段推断；缺省按上午。
            period = str(values.get("时段") or "").strip() or "上午"
            window = normalize_window(f"{observed[:10]} {period}")
            values["观测窗口"] = window

    def _settle_makeups(self, reading: dict[str, Any], values: dict[str, Any]) -> None:
        section = normalize_section(reading.get("河段") or values.get("河段"))
        window = normalize_window(reading.get("观测窗口") or values.get("观测窗口"))
        if not section or not window:
            return
        makeup = self.get_makeup_service()
        handover = makeup.find_active(section, window)
        if handover is None:
            return
        # 同一事务里改第二张模块表：写入后由 store 统一提交。
        with store.edit(makeup.MODULE):
            current = store.find(makeup.MODULE, int(handover["id"]))
            if current is None or current.get("status") not in ("待确认", "待领办", "已领办"):
                return
            if current.get("status") == "已领办":
                self._flag_visit_check(current, reading)
                return
            status_before = current.get("status")
            makeup._mark_closed(
                current,
                reading,
                f"迟到读数到达，原补测交班自动结束（结束前状态：{status_before}）",
            )
            store.link_ref(
                makeup.MODULE, int(current["id"]), "weather", int(reading["id"]), "late_reading")

    @staticmethod
    def _flag_visit_check(handover: dict[str, Any], reading: dict[str, Any]) -> None:
        """交班已领办：不自动结束，只提示工作人员回手机后确认是否还要走一趟。"""
        handover["迟到读数"] = WeatherMakeupService._reading_label(reading)
        handover["迟到读数编号"] = reading.get("id")
        handover["迟到报送人"] = str(reading.get("实际报送人") or "未署名")
        handover["迟到到达时间"] = now_text()
        handover["待出巡确认"] = True
        handover["出巡结论"] = "迟到读数已到，待现场确认是否仍需出巡"
        handover["处理结论"] = (
            f"领办后收到{handover.get('河段')}{handover.get('观测窗口')}迟到读数，"
            "请现场确认是否还要走一趟"
        )
        store.link_ref(
            WeatherMakeupService.MODULE,
            int(handover["id"]), "weather", int(reading["id"]), "late_reading")
        WeatherService._note_dispatch_task(handover, reading)

    @staticmethod
    def _note_dispatch_task(handover: dict[str, Any], reading: dict[str, Any]) -> None:
        """把迟到读数写到已派发的任务单上，工作人员回到手机也能看到。"""
        task_id = handover.get("派发任务编号")
        if not task_id:
            refs = store.get_refs_from(
                WeatherMakeupService.MODULE, int(handover["id"]), "makeup_dispatch")
            task_id = refs[0]["target_id"] if refs else None
        if not task_id:
            return
        with store.edit("dispatch"):
            task = store.find("dispatch", int(task_id))
            if task is None or "迟到读数已到" in str(task.get("备注说明")):
                return
            task["备注说明"] = (
                f"{task.get('备注说明') or ''}；"
                f"迟到读数已由{handover.get('迟到报送人') or '未署名'}送达，"
                "现场确认是否仍需补测"
            )
            task["完成状态"] = "待现场确认"
