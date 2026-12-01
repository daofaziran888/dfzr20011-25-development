"""补测交班单领域服务：把“本时段确实缺报”的河段交接给要出巡的人。

几个关键约束：

* 只有“成功读取且本时段确实没有记录”时才允许登记缺报；离线读取失败
  不能被当成“缺报”，否则会凭空生成现场补测任务。
* 同一河段、同一观测窗口最多只有一份待领交班，避免重复出巡。
* 迟到读数只按“河段 + 观测窗口”核对，A 段迟到不会结束 B 段交班。
* 待确认/待领办的交班遇到迟到读数自动结束；已领办的交班不自动结束，
  只标记“待现场确认”，工作人员回到手机后自行决定是否还要走一趟。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

ACTIVE_STATUSES = ("待确认", "待领办", "已领办")
CLOSED_STATUSES = ("已完成", "已消除", "已撤回")
READ_SUCCESS_VALUES = (
    "已读取且无记录",
    "读取成功且无记录",
    "读取成功，无记录",
    "无本时段读数",
    "本时段无读数",
    "已核对无读数",
)
READ_FAILURE_MARKERS = ("失败", "无法", "未读取", "超时", "不可用", "错误", "异常")

SECTION_KEYS = ("河段", "河段名称", "河段编号", "section", "river_section")
WINDOW_KEYS = ("观测窗口", "时段", "观测时段", "window", "observation_window")
CHECK_KEYS = ("读数核对", "读取状态", "读数状态", "核对状态", "核对结果", "读取结果",
              "read_status", "read_check")


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _first(values: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        text = _text(values.get(key))
        if text:
            return text
    return ""


def normalize_window(value: Any) -> str:
    """统一观测窗口写法：全角空格、连续空白都收敛成一个半角空格。"""
    return " ".join(_text(value).split())


def normalize_section(value: Any) -> str:
    return " ".join(_text(value).split())


def now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def current_window(at: datetime | None = None) -> str:
    moment = at or datetime.now()
    period = "上午" if moment.hour < 12 else "下午"
    return f"{moment:%Y-%m-%d} {period}"


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return _text(value).casefold() in ("1", "true", "yes", "y", "是", "失败", "failed")


class WeatherMakeupService(BaseModuleService):
    MODULE = "weather_makeup"
    ENTITY = "补测交班单"
    OPERATION_TERM = "登记补测交班"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "河段", "观测窗口", "缺报原因", "领办人", "出巡结论", "迟到读数", "迟到报送人",
        "派发任务单号", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["河段", "观测窗口"]
    STATUS_ORDER = ["待确认", "待领办", "已领办", "已完成", "已消除", "已撤回"]
    ACTION_RULES = {
        "确认交班": "待领办",
        "领办": "已领办",
        "派发补测": "已领办",
        "完成补测": "已完成",
        "确认无需出巡": "已消除",
        "撤回交班": "已撤回",
        # 兼容通用动作名
        "提交确认": "待确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回交班", "撤回记录"]

    # ── 登记 ────────────────────────────────────────────────

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit(self.MODULE):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        section = normalize_section(_first(values, SECTION_KEYS))
        window = normalize_window(_first(values, WINDOW_KEYS))
        check = _first(values, CHECK_KEYS)
        read_ok = values.get("read_ok")
        read_failed = _truthy(values.get("读取失败")) or _truthy(values.get("read_failed"))
        if read_ok is not None and not _truthy(read_ok):
            read_failed = True

        missing = [
            field for field in ("河段", "观测窗口")
            if not _first(values, SECTION_KEYS if field == "河段" else WINDOW_KEYS)
        ]
        if missing:
            return None, missing

        # 先区分“读取失败”和“读取成功但没有记录”。读不到数据时不能
        # 断言这个河段确切缺报，必须拒绝登记。
        if read_failed or (check and any(marker in check for marker in READ_FAILURE_MARKERS)):
            return None, [
                f"读数读取失败（{check or '来源不可用'}），无法确认"
                f"{(' ' + section) if section else '目标河段'}在"
                f"{(' ' + window) if window else '目标窗口'}是否缺报，"
                "不能据此登记补测交班"
            ]
        if not check:
            return None, [
                "缺少读数核对结果，无法区分“无本时段读数”与“离线读取失败”，不能登记补测交班"
            ]
        if check not in READ_SUCCESS_VALUES:
            return None, [
                f"读数核对结果「{check}」不足以确认缺报，请先成功读取本时段读数后再登记"
            ]

        readings = self._window_readings(section, window)
        if readings:
            latest = readings[-1]
            return None, [
                f"河段 {section} 在 {window} 已有气象读数"
                f"（{latest.get('登记编号') or latest.get('id')}），不属于缺报，不能登记补测交班"
            ]

        active = self.find_active(section, window)
        if active is not None:
            return None, [
                f"河段 {section} 在 {window} 已有待领的补测交班 {active.get('登记编号')}，请勿重复登记"
            ]

        now = now_text()
        rows = store.rows(self.MODULE)
        new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        entry: dict[str, Any] = {
            "id": new_id,
            "status": "待确认",
            "pending": True,
            "abnormal": False,
            "河段": section,
            "观测窗口": window,
            "缺报原因": _text(values.get("缺报原因") or values.get("reason"))
            or f"{window} 未收到{section}气象观测读数",
            "读数核对": "已读取且无记录",
            "核对依据": (
                f"读数核对：{check}；{section} 在 {window} 的气象记录 0 条"
            ),
            "核对来源": _text(values.get("核对来源") or values.get("read_source")) or "气象观测",
            "核对时间": now,
            "申请时间": now,
            "申请人": _text(values.get("申请人") or values.get("requested_by")) or "待指派",
            "最近读数登记编号": "",
            "迟到读数": "",
            "迟到读数编号": None,
            "迟到报送人": "",
            "迟到到达时间": "",
            "派发任务单号": "",
            "派发任务编号": None,
            "领办人": "",
            "领办时间": "",
            "出巡结论": "",
            "处理结论": "",
            "完成时间": "",
            "登记编号": _text(values.get("登记编号")) or f"WMAK-{new_id:04d}",
            "负责人": _text(values.get("负责人") or values.get("owner")) or "待指派",
            "生效版本": _text(values.get("生效版本")) or "v1.0",
            "备注说明": _text(values.get("备注说明")) or f"为{section}安排{window}气象补测",
        }
        rows.append(entry)
        return entry, []

    def create_error_message(self, errors: list[str]) -> str:
        """交班单的失败原因已经是完整句子，不再套“缺少必填字段”。"""
        if len(errors) == 1 and errors[0] not in self.REQUIRED_FIELDS:
            return errors[0]
        return f"缺少必填字段：{'、'.join(errors)}"

    # ── 查询 ────────────────────────────────────────────────

    def _window_readings(self, section: str, window: str) -> list[dict[str, Any]]:
        return [
            row for row in store.rows("weather")
            if normalize_section(row.get("河段")) == section
            and normalize_window(row.get("观测窗口")) == window
            and row.get("status") != "已撤回"
        ]

    def find_active(self, section: str, window: str) -> dict[str, Any] | None:
        section = normalize_section(section)
        window = normalize_window(window)
        return next(
            (
                row for row in store.rows(self.MODULE)
                if normalize_section(row.get("河段")) == section
                and normalize_window(row.get("观测窗口")) == window
                and row.get("status") in ACTIVE_STATUSES
            ),
            None,
        )

    def get_pending(self) -> list[dict[str, Any]]:
        return [row for row in store.rows(self.MODULE) if row.get("status") in ACTIVE_STATUSES]

    def pending_summary(self) -> dict[str, Any]:
        pending = self.get_pending()
        return {
            "count": len(pending),
            "待领办": sum(1 for row in pending if row.get("status") == "待领办"),
            "待确认": sum(1 for row in pending if row.get("status") == "待确认"),
            "已领办": sum(1 for row in pending if row.get("status") == "已领办"),
            "待现场确认": sum(1 for row in pending if row.get("待出巡确认")),
            "items": pending,
        }

    def known_sections(self) -> list[str]:
        sections: list[str] = []
        for module, field in (
            ("patrol_route", "负责河段"),
            ("weather", "河段"),
            (self.MODULE, "河段"),
        ):
            for row in store.rows(module):
                value = normalize_section(row.get(field))
                if value and value not in sections:
                    sections.append(value)
        return sections

    def window_gaps(
        self,
        window: str,
        sections: list[str] | None = None,
        *,
        read_ok: bool = True,
        source: str = "",
    ) -> dict[str, Any]:
        """核对某窗口的读数状态。

        读取失败与“已读取但无记录”必须明确区分：读取失败时所有河段都返回
        ``gap_status=未知``、``confirmed_missing=False``，前端也不能据此登记。
        """
        window = normalize_window(window) or current_window()
        source_text = _text(source)
        failed = (
            not read_ok
            or source_text in ("offline_failed", "unavailable", "读取失败", "离线读取失败")
        )
        checked_at = now_text()
        wanted = [normalize_section(item) for item in (sections or []) if normalize_section(item)]
        if not wanted:
            wanted = self.known_sections()
        if failed:
            return {
                "window": window,
                "read_status": "读取失败",
                "read_status_code": "read_failed",
                "read_ok": False,
                "reason": "read_failed",
                "message": "离线读取失败，无法确认各河段是否缺报，不能据此登记补测交班",
                "checked_at": checked_at,
                "sections": [
                    {
                        "河段": section,
                        "window": window,
                        "has_reading": False,
                        "reading_count": 0,
                        "reading_ids": [],
                        "latest_reading": None,
                        "confirmed_missing": False,
                        "gap_status": "未知",
                        "gap_status_code": "unknown",
                        "read_failed": True,
                        "active_handover": self.find_active(section, window),
                        "active_handover_status": (
                            self.find_active(section, window) or {}).get("status", ""),
                        "can_request_makeup": False,
                    }
                    for section in wanted
                ],
                "gaps": [],
                "pending_count": len(self.get_pending()),
                "confirmed_gap_count": 0,
            }

        details: list[dict[str, Any]] = []
        for section in wanted:
            readings = self._window_readings(section, window)
            active = self.find_active(section, window)
            has_reading = bool(readings)
            if has_reading:
                gap_status = "已有读数"
            elif active is not None:
                gap_status = "缺报"
            else:
                gap_status = "无读数"
            details.append({
                "河段": section,
                "window": window,
                "has_reading": has_reading,
                "reading_count": len(readings),
                "reading_ids": [row.get("id") for row in readings],
                "latest_reading": readings[-1] if readings else None,
                "confirmed_missing": not has_reading,
                "gap_status": gap_status,
                "gap_status_code": "has_reading" if has_reading else "no_reading",
                "active_handover": active,
                "active_handover_status": active.get("status") if active else "",
                "can_request_makeup": not has_reading and active is None,
            })

        gaps = [item for item in details if item["confirmed_missing"]]
        return {
            "window": window,
            "read_status": "已读取",
            "read_status_code": "ok",
            "read_ok": True,
            "reason": "no_reading_in_window" if gaps else "all_readings_present",
            "message": (
                f"已读取{window}读数：{len(gaps)}个河段缺报"
                if gaps else f"{window}各河段读数齐全"
            ),
            "checked_at": checked_at,
            "sections": details,
            "gaps": gaps,
            "pending_count": len(self.get_pending()),
            "confirmed_gap_count": len(gaps),
        }

    # ── 动作 ────────────────────────────────────────────────

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._run_action(entry_id, action)

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.ENTITY}可执行范围"

        current = entry.get("status")
        if action == "提交确认":
            if current not in ("草稿", "已撤回"):
                return None, f"交班单当前状态为{current}，无需重复提交"
            entry["status"] = "待确认"
            entry["pending"] = True
            return entry, "补测交班单已提交确认"

        if action == "确认交班":
            if current != "待确认":
                return None, f"只有待确认的交班单可以确认交班，当前状态为{current}"
            readings = self._window_readings(
                normalize_section(entry.get("河段")), normalize_window(entry.get("观测窗口")))
            if readings:
                latest = readings[-1]
                self._mark_closed(entry, latest, "登记交班前已有读数")
                return entry, "该窗口已有迟到读数，补测交班已自动结束，无需出巡"
            entry["status"] = "待领办"
            entry["pending"] = True
            entry["确认时间"] = now_text()
            entry["处理结论"] = "交班已发出，等待领办"
            return entry, "补测交班已确认并发出，等待领办"

        if action == "领办":
            if current != "待领办":
                return None, f"只有待领办的交班单可以领办，当前状态为{current}"
            entry["status"] = "已领办"
            entry["pending"] = True
            entry["领办人"] = _text(entry.get("领办人")) or _text(entry.get("负责人")) or "现场人员"
            entry["领办时间"] = now_text()
            entry["出巡结论"] = (
                "待现场确认是否仍需出巡" if entry.get("迟到读数编号") else "待现场补测"
            )
            entry["处理结论"] = "已领办，准备现场补测"
            return entry, f"补测交班已由{entry['领办人']}领办"

        if action == "派发补测":
            if current not in ("待领办", "待确认"):
                return None, f"只有待领办的交班单可以派发补测，当前状态为{current}"
            if entry.get("派发任务单号"):
                return None, f"补测交班已派发任务 {entry['派发任务单号']}，请勿重复派发"
            if current == "待确认":
                entry["确认时间"] = now_text()
            task = self._dispatch_locked(entry, assignee=None, operator=None)
            return entry, f"补测任务已派发（{task['登记编号']}），交班单已领办"

        if action == "完成补测":
            if current != "已领办":
                return None, f"只有已领办的交班单可以完成补测，当前状态为{current}"
            entry["status"] = "已完成"
            entry["pending"] = False
            entry["完成时间"] = now_text()
            entry["出巡结论"] = "已完成现场补测"
            entry["处理结论"] = (
                "迟到读数已到，现场补测仍已完成" if entry.get("迟到读数编号")
                else "现场补测已完成"
            )
            return entry, "补测已完成"

        if action == "确认无需出巡":
            if current != "已领办":
                return None, f"只有已领办的交班单可以确认无需出巡，当前状态为{current}"
            if not entry.get("迟到读数编号"):
                return None, "尚未收到该河段本窗口的迟到读数，不能确认无需出巡"
            entry["status"] = "已消除"
            entry["pending"] = False
            entry["出巡结论"] = "迟到读数已到，无需出巡"
            entry["处理结论"] = (
                f"迟到读数由{entry.get('迟到报送人') or '未署名'}送达，"
                "原补测无需再走一趟"
            )
            entry["完成时间"] = now_text()
            return entry, "已确认无需出巡，原补测交班结束"

        if action in ("撤回交班", "撤回记录"):
            if current not in ("待确认", "待领办"):
                return None, f"只有待确认或待领办的交班单可以撤回，当前状态为{current}"
            entry["status"] = "已撤回"
            entry["pending"] = False
            entry["abnormal"] = True
            entry["处理结论"] = "交班已撤回"
            return entry, "补测交班已撤回"

        return None, f"动作「{action}」不属于{self.ENTITY}可执行范围"

    def _mark_closed(self, entry: dict[str, Any], reading: dict[str, Any], note: str) -> None:
        entry["status"] = "已消除"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["迟到读数"] = self._reading_label(reading)
        entry["迟到读数编号"] = reading.get("id")
        entry["迟到报送人"] = _text(reading.get("实际报送人")) or "未署名"
        entry["迟到到达时间"] = now_text()
        entry["出巡结论"] = "迟到读数已到，无需出巡"
        entry["处理结论"] = note

    @staticmethod
    def _reading_label(reading: dict[str, Any]) -> str:
        return (
            f"{reading.get('登记编号') or ('WEAT-%04d' % int(reading.get('id', 0)))}"
            f"（{reading.get('观测时间') or reading.get('观测窗口') or ''}）"
        )

    # ── 任务派发 ────────────────────────────────────────────

    def dispatch_entry(
        self,
        entry_id: int,
        *,
        assignee: str | None = None,
        operator: str | None = None,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, None, f"补测交班单 {entry_id} 不存在或已归档"
            if entry.get("status") not in ("待领办", "待确认"):
                return None, None, (
                    f"补测交班单当前状态为{entry.get('status')}，不能派发现场补测"
                )
            if entry.get("派发任务单号"):
                return None, None, f"补测交班已派发任务 {entry['派发任务单号']}，请勿重复派发"
            if entry.get("status") == "待确认":
                entry["确认时间"] = now_text()
            task = self._dispatch_locked(entry, assignee=assignee, operator=operator)
            return entry, task, f"补测任务已派发（{task['登记编号']}），交班单已领办"

    def _dispatch_locked(
        self,
        entry: dict[str, Any],
        *,
        assignee: str | None,
        operator: str | None,
    ) -> dict[str, Any]:
        """在已开启的交班单事务内创建任务派发单。"""
        section = _text(entry.get("河段"))
        window = _text(entry.get("观测窗口"))
        person = _text(assignee) or _text(entry.get("负责人"))
        if not person or person == "待指派":
            person = "现场补测人员"
        dispatch_rows = store.rows("dispatch")
        task_id = max((int(row.get("id", 0)) for row in dispatch_rows), default=0) + 1
        late_note = ""
        if entry.get("迟到读数编号"):
            late_note = (
                f"；迟到读数已由{entry.get('迟到报送人') or '未署名'}送达，"
                "现场确认是否仍需补测"
            )
        task = {
            "id": task_id,
            "status": "已确认",
            "pending": False,
            "abnormal": False,
            "任务内容": f"现场补测：{section} {window} 气象缺报补测",
            "指派人员": person,
            "执行时段": window,
            "完成状态": "待执行",
            "登记编号": f"DISP-{task_id:04d}",
            "负责人": _text(operator) or "河长",
            "生效版本": "v1.0",
            "备注说明": (
                f"由补测交班单 {entry.get('登记编号')} 办理现场补测"
                f"（缺报原因：{entry.get('缺报原因')}）{late_note}"
            ),
        }
        dispatch_rows.append(task)
        store.save_module("dispatch", dispatch_rows)
        store.link_ref(self.MODULE, int(entry["id"]), "dispatch", task_id, "makeup_dispatch")
        entry["status"] = "已领办"
        entry["pending"] = True
        entry["领办人"] = person
        entry["领办时间"] = now_text()
        entry["派发任务单号"] = task["登记编号"]
        entry["派发任务编号"] = task_id
        entry["出巡结论"] = (
            "待现场确认是否仍需出巡" if entry.get("迟到读数编号") else "待现场补测"
        )
        entry["处理结论"] = f"已派发现场补测任务 {task['登记编号']}"
        return task

    def get_history(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        late_readings = []
        for ref in store.get_refs_from(self.MODULE, entry_id, "late_reading"):
            reading = store.find(ref["target_module"], ref["target_id"])
            if reading is not None:
                late_readings.append(reading)
        if not late_readings and entry.get("迟到读数编号"):
            reading = store.find("weather", int(entry["迟到读数编号"]))
            if reading is not None:
                late_readings.append(reading)
        dispatches = []
        for ref in store.get_refs_from(self.MODULE, entry_id, "makeup_dispatch"):
            task = store.find(ref["target_module"], ref["target_id"])
            if task is not None:
                dispatches.append(task)
        return {
            "handover": entry,
            "reason": entry.get("缺报原因"),
            "read_check": {
                "读数核对": entry.get("读数核对"),
                "核对依据": entry.get("核对依据"),
                "核对来源": entry.get("核对来源"),
                "核对时间": entry.get("核对时间"),
            },
            "late_readings": late_readings,
            "late_reporter": entry.get("迟到报送人") or "",
            "dispatches": dispatches,
            "still_needs_visit": entry.get("status") == "已领办",
            "outcome": entry.get("出巡结论"),
        }
