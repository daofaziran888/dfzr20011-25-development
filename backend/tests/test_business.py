"""业务测试：覆盖巡护→采样→事件→整改全链路，以及离线同步逻辑。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def fresh_store():
    """创建独立测试 Store 实例"""
    db_path = tempfile.mktemp(suffix=f"_{unittest.TestCase.id.__name__}.sqlite3")
    db_file = Path(db_path)
    db_file.unlink(missing_ok=True)
    os.environ["WORKBENCH_DB"] = db_path

    # 重载 store 单例
    import app.store as sm
    sm.store.path = Path(db_path)
    sm.store.__init__()
    return sm.store


def teardown_store():
    """清理测试数据库"""
    db_path = os.environ.get("WORKBENCH_DB", "")
    if db_path:
        Path(db_path).unlink(missing_ok=True)


from app.store import store
from app.services.patrol_route import PatrolRouteService
from app.services.water_sample import WaterSampleService
from app.services.species import SpeciesService
from app.services.pollution import PollutionService
from app.services.photo import PhotoService
from app.services.marker import MarkerService
from app.services.report import ReportService
from app.services.offline_sync import OfflineSyncService


class TestPatrolToDispatchChain(unittest.TestCase):
    """测试：巡护路线发布→自动生成任务单"""

    @classmethod
    def setUpClass(cls):
        cls._db_path = tempfile.mktemp(suffix="_patrol.sqlite3")
        Path(cls._db_path).unlink(missing_ok=True)
        os.environ["WORKBENCH_DB"] = cls._db_path
        import app.store as sm
        sm.store.path = Path(cls._db_path)
        sm.store.__init__()
        cls.patrol = PatrolRouteService()

    @classmethod
    def tearDownClass(cls):
        Path(cls._db_path).unlink(missing_ok=True)

    def test_01_patrol_route_has_5_seeds(self):
        """巡护路线应有5条种子数据"""
        rows = store.rows("patrol_route")
        self.assertEqual(len(rows), 5)

    def test_02_publish_route_generates_dispatch(self):
        """发布路线时自动生成任务派发单"""
        before = len(store.rows("dispatch"))
        with store.edit("patrol_route"):
            for r in store.rows("patrol_route"):
                if r["id"] == 3:
                    r["status"] = "待确认"
        entry, msg = self.patrol.run_action(3, "发布路线")
        self.assertIsNotNone(entry)
        self.assertIn("已自动生成任务派发单", msg)
        after = len(store.rows("dispatch"))
        self.assertGreater(after, before)

    def test_03_route_detail_includes_related_data(self):
        """路线详情包含关联的水样、物种和界桩途经点"""
        detail = self.patrol.get_route_detail(1)
        self.assertIsNotNone(detail)
        self.assertIn("route", detail)
        self.assertIn("samples", detail)
        self.assertIn("species", detail)
        self.assertIn("waypoints", detail)


class TestWaterSampleSpeciesChain(unittest.TestCase):
    """测试：水质采样关联巡护路线，物种观察关联同一路线"""

    @classmethod
    def setUpClass(cls):
        cls._db_path = tempfile.mktemp(suffix="_water.sqlite3")
        Path(cls._db_path).unlink(missing_ok=True)
        os.environ["WORKBENCH_DB"] = cls._db_path
        import app.store as sm
        sm.store.path = Path(cls._db_path)
        sm.store.__init__()
        cls.water = WaterSampleService()
        cls.species = SpeciesService()

    @classmethod
    def tearDownClass(cls):
        Path(cls._db_path).unlink(missing_ok=True)

    def test_04_create_sample_linked_to_route(self):
        """创建水质采样并关联巡护路线"""
        values = {
            "采样点": "测试采样点A", "pH值": "7.0", "溶解氧": "6.0mg/L",
            "浊度值": "10NTU", "登记编号": "WATE-T001",
            "负责人": "测试员", "生效版本": "v1.0", "备注说明": "测试关联",
        }
        entry, missing = self.water.create_with_route(values, route_id=1)
        self.assertIsNotNone(entry)
        self.assertEqual(missing, [])
        route_samples = store.get_route_samples(1)
        self.assertTrue(any(s["id"] == entry["id"] for s in route_samples))

    def test_05_create_species_linked_to_same_route(self):
        """同一巡护路线创建物种观察"""
        values = {
            "物种名称": "测试鱼类", "个体数量": 5, "观察生境": "浅水区",
            "行为描述": "游动", "登记编号": "SPEC-T001",
            "负责人": "测试员", "生效版本": "v1.0", "备注说明": "测试",
        }
        entry, missing = self.species.create_with_route(values, route_id=1)
        self.assertIsNotNone(entry)
        self.assertEqual(missing, [])
        route_species = store.get_route_species(1)
        self.assertGreaterEqual(len(route_species), 1)


class TestPollutionRectifyChain(unittest.TestCase):
    """测试：污染事件→整改督办→简报汇总"""

    @classmethod
    def setUpClass(cls):
        cls._db_path = tempfile.mktemp(suffix="_pollution.sqlite3")
        Path(cls._db_path).unlink(missing_ok=True)
        os.environ["WORKBENCH_DB"] = cls._db_path
        import app.store as sm
        sm.store.path = Path(cls._db_path)
        sm.store.__init__()
        cls.pollution = PollutionService()

    @classmethod
    def tearDownClass(cls):
        Path(cls._db_path).unlink(missing_ok=True)

    def test_06_report_pollution_creates_rectify(self):
        """上报污染事件时自动生成整改督办单"""
        with store.edit("pollution"):
            for r in store.rows("pollution"):
                if r["id"] == 3:
                    r["status"] = "待确认"
        before_rectify = len(store.rows("rectify"))
        entry, msg = self.pollution.run_action(3, "上报事件")
        self.assertIsNotNone(entry)
        self.assertIn("已自动生成整改督办单", msg)
        after_rectify = len(store.rows("rectify"))
        self.assertGreater(after_rectify, before_rectify)

    def test_07_pollution_has_rectifications(self):
        """确认污染事件关联的整改单"""
        rectifications = self.pollution.get_rectifications(1)
        self.assertIsInstance(rectifications, list)

    def test_08_generate_report_from_pollutions(self):
        """从污染事件和整改数据生成月度简报"""
        report_svc = ReportService()
        entry, missing = report_svc.generate_from_pollutions(
            "2026年10月", "淮河入河口", "王河长"
        )
        self.assertIsNotNone(entry)
        self.assertEqual(missing, [])
        self.assertIn("10月", entry["简报周期"])


class TestPhotoLinkage(unittest.TestCase):
    """测试：现场影像绑定到采样和岸线记录"""

    @classmethod
    def setUpClass(cls):
        cls._db_path = tempfile.mktemp(suffix="_photo.sqlite3")
        Path(cls._db_path).unlink(missing_ok=True)
        os.environ["WORKBENCH_DB"] = cls._db_path
        import app.store as sm
        sm.store.path = Path(cls._db_path)
        sm.store.__init__()
        cls.photo = PhotoService()

    @classmethod
    def tearDownClass(cls):
        Path(cls._db_path).unlink(missing_ok=True)

    def test_09_link_photo_to_sample(self):
        """影像绑定到水质采样记录"""
        result = self.photo.link_to_sample(1, 1)
        self.assertTrue(result)
        photos = store.get_sample_photos(1)
        self.assertTrue(any(p["id"] == 1 for p in photos))

    def test_10_link_photo_to_bankline(self):
        """影像绑定到岸线变化记录"""
        result = self.photo.link_to_bankline(2, 2)
        self.assertTrue(result)


class TestMarkerWaypoint(unittest.TestCase):
    """测试：界桩作为巡护路线途经点"""

    @classmethod
    def setUpClass(cls):
        cls._db_path = tempfile.mktemp(suffix="_marker.sqlite3")
        Path(cls._db_path).unlink(missing_ok=True)
        os.environ["WORKBENCH_DB"] = cls._db_path
        import app.store as sm
        sm.store.path = Path(cls._db_path)
        sm.store.__init__()
        cls.marker = MarkerService()

    @classmethod
    def tearDownClass(cls):
        Path(cls._db_path).unlink(missing_ok=True)

    def test_11_add_marker_as_waypoint(self):
        """界桩添加为巡护路线途经点"""
        result = self.marker.add_to_route(1, 1)
        self.assertTrue(result)
        waypoints = store.get_route_waypoints(1)
        self.assertTrue(any(w["id"] == 1 for w in waypoints))

    def test_12_add_marker_to_route_fails_for_nonexistent(self):
        """不存在的界桩添加失败"""
        result = self.marker.add_to_route(999, 1)
        self.assertFalse(result)


class TestOfflineSync(unittest.TestCase):
    """测试：离线同步批量回传"""

    @classmethod
    def setUpClass(cls):
        cls._db_path = tempfile.mktemp(suffix="_sync.sqlite3")
        Path(cls._db_path).unlink(missing_ok=True)
        os.environ["WORKBENCH_DB"] = cls._db_path
        import app.store as sm
        sm.store.path = Path(cls._db_path)
        sm.store.__init__()
        cls.sync = OfflineSyncService()

    @classmethod
    def tearDownClass(cls):
        Path(cls._db_path).unlink(missing_ok=True)

    def test_13_receive_offline_sample_batch(self):
        """接收离线批量水质采样数据"""
        before = len(store.rows("water_sample"))
        batch = [
            {
                "_module": "water_sample", "_route_id": 1,
                "采样点": "离线采样点1", "pH值": "7.1", "溶解氧": "5.8mg/L",
                "浊度值": "15NTU", "登记编号": "WATE-O1",
                "负责人": "离线端", "生效版本": "v1.0", "备注说明": "离线回传",
            },
            {
                "_module": "water_sample", "_route_id": 1,
                "采样点": "离线采样点2", "pH值": "6.9", "溶解氧": "4.5mg/L",
                "浊度值": "22NTU", "登记编号": "WATE-O2",
                "负责人": "离线端", "生效版本": "v1.0", "备注说明": "离线回传",
            },
        ]
        result = self.sync.receive_offline_batch(batch)
        self.assertEqual(result["received"], 2)
        self.assertEqual(result["synced"], 2)
        self.assertEqual(result["failed"], 0)
        after = len(store.rows("water_sample"))
        self.assertEqual(after, before + 2)

    def test_14_offline_sync_with_invalid_module(self):
        """离线同步未知模块应报错"""
        batch = [{"_module": "nonexistent_module", "field": "value"}]
        result = self.sync.receive_offline_batch(batch)
        self.assertEqual(result["synced"], 0)
        self.assertEqual(result["failed"], 1)

    def test_15_offline_sync_records_log(self):
        """离线同步后生成同步日志"""
        before = len(store.rows("offline_sync"))
        batch = [{
            "_module": "weather",
            "观测时间": "2026-11-28", "气温": "15°C",
            "风速": "3级", "降雨量": "0mm",
            "登记编号": "WEAT-O1", "负责人": "离线端",
            "生效版本": "v1.0", "备注说明": "离线回传",
        }]
        self.sync.receive_offline_batch(batch)
        after = len(store.rows("offline_sync"))
        self.assertGreater(after, before)

    def test_16_offline_sync_species_with_route(self):
        """离线同步物种观察并关联巡护路线"""
        batch = [{
            "_module": "species", "_route_id": 2,
            "物种名称": "测试候鸟", "个体数量": 12,
            "观察生境": "湿地", "行为描述": "迁徙停歇",
            "登记编号": "SPEC-O1", "负责人": "离线端",
            "生效版本": "v1.0", "备注说明": "离线回传",
        }]
        result = self.sync.receive_offline_batch(batch)
        self.assertEqual(result["synced"], 1)
        route_species = store.get_route_species(2)
        self.assertGreater(len(route_species), 0)


from app.services.weather import WeatherService
from app.services.weather_makeup import WeatherMakeupService


class TestWeatherMakeupHandover(unittest.TestCase):
    """测试：河段 A/B 天气缺报 → 补测交班 → 迟到读数 → 派发现场补测。

    覆盖领办前后放进迟到读数的两种情况，确认 A 段迟到不会结束 B 段的交班。
    """

    WINDOW = "2026-12-01 上午"

    @classmethod
    def setUpClass(cls):
        cls._db_path = tempfile.mktemp(suffix="_makeup.sqlite3")
        Path(cls._db_path).unlink(missing_ok=True)
        os.environ["WORKBENCH_DB"] = cls._db_path
        import app.store as sm
        sm.store.path = Path(cls._db_path)
        sm.store.__init__()
        cls.makeup = WeatherMakeupService()
        cls.weather = WeatherService()

    @classmethod
    def tearDownClass(cls):
        Path(cls._db_path).unlink(missing_ok=True)

    def _new_handover(self, section):
        entry, missing = self.makeup.create_entry({
            "河段": section,
            "观测窗口": self.WINDOW,
            "读数核对": "已读取且无记录",
            "申请人": "王河长",
            "负责人": "张巡护" if section.endswith("A") else "李监测",
        })
        self.assertEqual(missing, [])
        self.assertEqual(entry["status"], "待确认")
        return entry

    def _late_reading(self, section, reporter, code):
        entry, missing = self.weather.create_entry({
            "河段": section, "观测窗口": self.WINDOW, "观测时间": "2026-12-01",
            "气温": "9°C", "风速": "2级", "降雨量": "0mm",
            "实际报送人": reporter, "登记编号": code,
        })
        self.assertEqual(missing, [])
        return entry

    def test_17_read_failure_is_not_a_confirmed_gap(self):
        """离线读取失败不能当成缺报，也不能据此登记交班。"""
        failed = self.makeup.window_gaps(self.WINDOW, ["河段A", "河段B"], read_ok=False)
        self.assertEqual(failed["read_status_code"], "read_failed")
        self.assertFalse(failed["read_ok"])
        self.assertEqual(failed["confirmed_gap_count"], 0)
        self.assertEqual(len(failed["sections"]), 2)
        self.assertTrue(all(item["gap_status"] == "未知" for item in failed["sections"]))
        self.assertTrue(all(not item["confirmed_missing"] for item in failed["sections"]))
        self.assertTrue(all(not item["can_request_makeup"] for item in failed["sections"]))
        self.assertTrue(all(not gap["confirmed_missing"] for gap in failed["gaps"]))

        entry, missing = self.makeup.create_entry({
            "河段": "河段A", "观测窗口": self.WINDOW, "读数核对": "离线读取失败",
        })
        self.assertIsNone(entry)
        self.assertTrue(any("读取失败" in reason for reason in missing))

        entry, missing = self.makeup.create_entry({
            "河段": "河段A", "观测窗口": self.WINDOW,
        })
        self.assertIsNone(entry, "没有读数核对结果时不能断言缺报")

    def test_18_late_reading_before_and_after_claim(self):
        """领办前迟到：A 自动结束；领办后迟到：B 保留待现场确认。"""
        section_a, section_b = "河段A", "河段B"
        entry_a = self._new_handover(section_a)
        entry_b = self._new_handover(section_b)

        # 同一段同一窗口只能有一份待领交班
        duplicate, missing = self.makeup.create_entry({
            "河段": section_a, "观测窗口": self.WINDOW, "读数核对": "已读取且无记录",
        })
        self.assertIsNone(duplicate)
        self.assertIn("已有待领的补测交班", missing[0])

        # 申请确认还没返回，A 的迟到读数先到了
        reading_a = self._late_reading(section_a, "赵巡护", "WEAT-9001")
        closed_a = store.find(self.makeup.MODULE, entry_a["id"])
        self.assertEqual(closed_a["status"], "已消除")
        self.assertFalse(closed_a["pending"])
        self.assertEqual(closed_a["迟到报送人"], "赵巡护")

        # B 不随 A 的迟到读数自动结束
        still_b = store.find(self.makeup.MODULE, entry_b["id"])
        self.assertEqual(still_b["status"], "待确认")

        # B 确认并派发，交班转为已领办
        self.makeup.run_action(entry_b["id"], "确认交班")
        entry_b, task, message = self.makeup.dispatch_entry(
            entry_b["id"], assignee="王巡护", operator="李河长")
        self.assertIsNotNone(task)
        self.assertEqual(entry_b["status"], "已领办")
        self.assertEqual(task["任务内容"].count("现场补测"), 1)
        self.assertIn(section_b, task["任务内容"])

        # 派出之后 B 的迟到读数到了：不能自动结束，只提示现场确认
        self._late_reading(section_b, "孙巡护", "WEAT-9002")
        claimed_b = store.find(self.makeup.MODULE, entry_b["id"])
        self.assertEqual(claimed_b["status"], "已领办")
        self.assertTrue(claimed_b["待出巡确认"])
        self.assertIn("待现场确认", claimed_b["出巡结论"])
        # 派发的任务单也要能看到迟到读数，工作人员回到手机才知道是否还得走一趟
        task_row = store.find("dispatch", task["id"])
        self.assertIn("迟到读数已由孙巡护送达", task_row["备注说明"])
        self.assertEqual(task_row["完成状态"], "待现场确认")

        # 回看：当时为什么缺报、谁送来的、派了哪张单
        history_a = self.makeup.get_history(entry_a["id"])
        self.assertIn(section_a, history_a["reason"])
        self.assertEqual(history_a["late_reporter"], "赵巡护")
        self.assertFalse(history_a["still_needs_visit"])
        history_b = self.makeup.get_history(entry_b["id"])
        self.assertTrue(history_b["still_needs_visit"])
        self.assertEqual(history_b["late_reporter"], "孙巡护")
        self.assertEqual(
            [reading["实际报送人"] for reading in history_b["late_readings"]], ["孙巡护"])
        self.assertEqual([task["登记编号"] for task in history_b["dispatches"]], ["DISP-0005"])

        # 工作人员回到手机后确认无需出巡，原补测交班才结束
        finished, message = self.makeup.run_action(entry_b["id"], "确认无需出巡")
        self.assertEqual(finished["status"], "已消除")
        self.assertIn("无需再走一趟", finished["处理结论"])

        pending = self.makeup.pending_summary()
        self.assertEqual(pending["count"], 0)

    def test_19_reading_already_present_is_not_a_gap(self):
        """本窗口有读数时，不允许登记缺报。"""
        self._late_reading("河段C", "周巡护", "WEAT-9003")
        gaps = self.makeup.window_gaps(self.WINDOW, ["河段C"])
        self.assertFalse(gaps["gaps"], "已有读数的河段不应算作缺报")
        entry, missing = self.makeup.create_entry({
            "河段": "河段C", "观测窗口": self.WINDOW, "读数核对": "已读取且无记录",
        })
        self.assertIsNone(entry)
        self.assertIn("已有气象读数", missing[0])


if __name__ == "__main__":
    unittest.main()