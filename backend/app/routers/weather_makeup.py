"""河段天气缺报与补测交班接口。

单独挂载 `/api/weather-makeup`，避免被通用资源路由 `/{module}/{entry_id}`
抢先匹配。缺报判断和状态流转全部在 `WeatherMakeupService` 里完成。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult
from app.services.weather_makeup import WeatherMakeupService

router = APIRouter(prefix="/api/weather-makeup", tags=["天气缺报补测"])


@router.get("/pending")
def weather_makeup_pending() -> dict[str, Any]:
    """手机端待办：各河段还没出巡的补测交班。"""
    return WeatherMakeupService().pending_summary()


@router.get("/read-check")
def weather_makeup_read_check(
    window: str | None = Query(default=None),
    sections: list[str] | None = Query(default=None),
    read_ok: bool = Query(default=True),
    source: str | None = Query(default=None),
) -> dict[str, Any]:
    """读取指定窗口的气象读数并核对缺报。

    ``read_ok=false`` 表示离线读取失败：此时所有河段一律返回未知状态，
    不能据此登记缺报。
    """
    return WeatherMakeupService().window_gaps(
        window or "", sections, read_ok=read_ok, source=source or "")


@router.get("/{entry_id}/history")
def weather_makeup_history(entry_id: int) -> dict[str, Any]:
    """回看交班单：当时为什么缺报、迟到读数由谁送达、派发了哪张任务单。"""
    result = WeatherMakeupService().get_history(entry_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"补测交班单 {entry_id} 不存在或已归档")
    return result


@router.post("/{entry_id}/dispatch", response_model=ActionResult)
def weather_makeup_dispatch(
    entry_id: int,
    assignee: str | None = Query(default=None),
    operator: str | None = Query(default=None),
) -> ActionResult:
    """用补测交班单办理现场补测：生成一张任务派发单并领办交班。"""
    entry, task, message = WeatherMakeupService().dispatch_entry(
        entry_id, assignee=assignee, operator=operator)
    if entry is None:
        return ActionResult(ok=False, message=message)
    return ActionResult(ok=True, message=message, entry={**entry, "任务派发单": task})
