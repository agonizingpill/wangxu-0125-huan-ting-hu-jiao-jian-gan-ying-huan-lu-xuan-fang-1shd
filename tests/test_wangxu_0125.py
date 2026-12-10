"""任务 wangxu-0125 的叙事验收测试。

三段业务约定：

1. 呼叫间登记反复修改座位数（来回八次），原地未动的原环路每次点名都在
   在用名册中；
2. 两间房当天迁到东楼，班前容量只够验一间：四人间（开班早）归本班，
   十二人间留给下一班；按环路号可查派工结果；新址未核验前，晚到的旧址
   合格记录不能让任何一间恢复在用；派工回执重试不重复派工；
3. 全楼 64 条环路时，连续 40 次取整份在用名册，至少 38 次在 8 毫秒内返回。
"""
import io
import json
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from runtime import dispatch
from runtime.errors import BusinessError
from runtime.storage import connect
from domain import rooms, loops, roster, relocation
import app as app_module

DAY = "2026-12-10"


class NarrativeCase(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "wangxu-0125.sqlite3"
        self.conn = connect(self.path)
        self.addCleanup(self.conn.close)
        roster.clear_cache()

    def commit(self):
        self.conn.commit()

    def dispatch_rows(self, loop_ref):
        return self.conn.execute(
            "SELECT * FROM verification_dispatches WHERE loop_ref=?",
            (loop_ref,),
        ).fetchall()


class SeatChurnRosterTests(NarrativeCase):
    """段落一：座位数来回改八次，原环路始终在册。"""

    def test_eight_seat_changes_keep_original_loop(self):
        room = rooms.apply(self.conn, {
            "ref": "room-churn", "building": "西楼", "seats": 8,
        }, "operator")
        self.assertEqual(room["revision"], 1)
        original = loops.apply(self.conn, {
            "ref": "loop-original", "room_key": "room-churn",
            "protocol": "IEC60118", "signal": 92, "rooms": "room-churn",
        }, "operator")
        self.assertEqual(original["revision"], 1)

        for change in range(8):
            seats = 4 if change % 2 == 0 else 12
            current_revision = rooms.current(self.conn, "room-churn")["revision"]
            updated = rooms.apply(self.conn, {
                "ref": "room-churn", "building": "西楼", "seats": seats,
                "expected_revision": current_revision,
                "source": "设备员修改座位数",
            }, "operator")
            self.assertEqual(updated["seats"], seats)

            live = loops.read_live(self.conn, "loop-original")
            self.assertIsNotNone(live, f"loop vanished after seat change {change + 1}")
            self.assertEqual(live["ref"], "loop-original")

            inspected = loops.inspect(self.conn, {"ref": "loop-original"}, "viewer")
            self.assertEqual(inspected["status"], "current")

            listed = loops.available(self.conn, {"limit": 100}, "viewer")
            self.assertIn("loop-original", [e["ref"] for e in listed["entries"]])

            roll = roster.roster(self.conn, {}, "viewer")
            self.assertIn("loop-original", [e["ref"] for e in roll["entries"]])

        final_room = rooms.current(self.conn, "room-churn")
        self.assertEqual(final_room["revision"], 9)
        history = rooms.history(self.conn, {"ref": "room-churn", "limit": 20}, "operator")
        self.assertEqual(len(history["revisions"]), 9)
        # 环路自身从未被改写，仍是第 1 版。
        loop_history = loops.history(self.conn, {"ref": "loop-original", "limit": 5}, "operator")
        self.assertEqual([r["revision"] for r in loop_history["revisions"]], [1])


class EastBuildingMigrationDispatchTests(NarrativeCase):
    """段落二：东楼迁址、容量分班、新址核验门控、幂等派工。"""

    def build_two_rooms(self):
        rooms.apply(self.conn, {
            "ref": "room-4", "building": "西楼", "seats": 4,
        }, "operator")
        loops.apply(self.conn, {
            "ref": "loop-4", "room_key": "room-4", "protocol": "IEC60118",
            "signal": 88, "rooms": "room-4",
        }, "operator")
        rooms.apply(self.conn, {
            "ref": "room-12", "building": "西楼", "seats": 12,
        }, "operator")
        loops.apply(self.conn, {
            "ref": "loop-12", "room_key": "room-12", "protocol": "IEC60118",
            "signal": 90, "rooms": "room-12",
        }, "operator")
        self.assertEqual(
            rooms.current(self.conn, "room-12")["seats"]
            - rooms.current(self.conn, "room-4")["seats"], 8)

    def move_two_rooms(self):
        relocation.record_verification(self.conn, {
            "ref": "ver-old-4", "room": "room-4", "building": "西楼",
            "result": "qualified", "day": "2026-12-09",
        }, "operator")
        relocation.record_verification(self.conn, {
            "ref": "ver-old-12", "room": "room-12", "building": "西楼",
            "result": "qualified", "day": "2026-12-09",
        }, "operator")
        relocation.record_move(self.conn, {
            "ref": "move-east-4", "room": "room-4", "loop": "loop-4",
            "from_building": "西楼", "to_building": "东楼",
            "day": DAY, "shift_start": "08:00", "seats": 4,
        }, "operator")
        relocation.record_move(self.conn, {
            "ref": "move-east-12", "room": "room-12", "loop": "loop-12",
            "from_building": "西楼", "to_building": "东楼",
            "day": DAY, "shift_start": "09:00", "seats": 12,
        }, "operator")

    def test_capacity_one_splits_shifts_by_early_start(self):
        self.build_two_rooms()
        self.move_two_rooms()
        plan = relocation.plan_dispatches(self.conn, {
            "building": "东楼", "day": DAY, "capacity": 1,
        }, "operator")
        self.assertEqual(plan["count"], 2)
        self.assertEqual([d["loop_ref"] for d in plan["current"]], ["loop-4"])
        self.assertEqual([d["loop_ref"] for d in plan["next"]], ["loop-12"])
        self.assertEqual(plan["current"][0]["shift"], "本班")
        self.assertEqual(plan["next"][0]["shift"], "下一班")

        # 设备员按环路号查派工结果。
        for loop_ref, room_ref, shift in (
            ("loop-4", "room-4", "本班"),
            ("loop-12", "room-12", "下一班"),
        ):
            found = relocation.dispatch_by_loop(
                self.conn, {"loop": loop_ref}, "operator")
            self.assertEqual(found["room_ref"], room_ref)
            self.assertEqual(found["shift"], shift)
            self.assertEqual(found["building"], "东楼")

    def test_natural_retry_does_not_duplicate_dispatch(self):
        self.build_two_rooms()
        self.move_two_rooms()
        relocation.plan_dispatches(self.conn, {"day": DAY, "capacity": 1}, "operator")
        first = relocation.create_dispatch(self.conn, {
            "loop": "loop-4", "day": DAY, "shift": "本班",
        }, "operator")
        second = relocation.create_dispatch(self.conn, {
            "loop": "loop-4", "day": DAY, "shift": "本班",
        }, "operator")
        self.assertEqual(first["ref"], second["ref"])
        self.assertTrue(second["replayed"])
        self.assertEqual(len(self.dispatch_rows("loop-4")), 1)
        # 再次规划整个批次同样不产生重复工单。
        again = relocation.plan_dispatches(self.conn, {"day": DAY, "capacity": 1}, "operator")
        self.assertEqual(again["count"], 2)
        self.assertEqual(len(self.dispatch_rows("loop-4")), 1)
        self.assertEqual(len(self.dispatch_rows("loop-12")), 1)

    def test_late_old_site_pass_cannot_restore_room(self):
        self.build_two_rooms()
        self.move_two_rooms()
        relocation.plan_dispatches(self.conn, {"day": DAY, "capacity": 1}, "operator")

        # 两台都还没验过新址；此时迟到的旧址合格记录到达。
        relocation.record_verification(self.conn, {
            "ref": "ver-late-old-4", "room": "room-4", "building": "西楼",
            "result": "合格", "day": DAY, "note": "晚到的旧址合格记录",
        }, "operator")
        relocation.record_verification(self.conn, {
            "ref": "ver-late-old-12", "room": "room-12", "building": "西楼",
            "result": "qualified", "day": DAY, "note": "late old-site record",
        }, "operator")

        status4 = relocation.room_status(self.conn, {"room": "room-4"}, "operator")
        status12 = relocation.room_status(self.conn, {"loop": "loop-12"}, "operator")
        self.assertFalse(status4["in_use"])
        self.assertEqual(status4["state"], "awaiting_new_site_verification")
        self.assertFalse(status12["in_use"])
        self.assertEqual(status12["state"], "awaiting_new_site_verification")

        gated = roster.active_roster(self.conn, {}, "viewer")
        gated_refs = [e["ref"] for e in gated["entries"]]
        self.assertNotIn("loop-4", gated_refs)
        self.assertNotIn("loop-12", gated_refs)

        full = roster.roster(self.conn, {}, "viewer")
        by_ref = {e["ref"]: e for e in full["entries"]}
        self.assertTrue(by_ref["loop-4"]["pending_new_site"])
        self.assertFalse(by_ref["loop-4"]["in_use"])
        self.assertTrue(by_ref["loop-12"]["pending_new_site"])

        # 本班只验四人间的新址；验完它恢复在用，十二人间仍留给下一班。
        done = relocation.complete_dispatch(self.conn, {
            "loop": "loop-4", "result": "qualified", "day": DAY,
        }, "operator")
        self.assertEqual(done["verification"]["building"], "东楼")
        self.assertEqual(done["verification"]["qualified"], 1)
        self.assertTrue(relocation.room_status(self.conn, {"room": "room-4"}, "operator")["in_use"])
        self.assertFalse(relocation.room_status(self.conn, {"room": "room-12"}, "operator")["in_use"])
        gated_after = [e["ref"] for e in roster.active_roster(self.conn, {}, "viewer")["entries"]]
        self.assertIn("loop-4", gated_after)
        self.assertNotIn("loop-12", gated_after)

        # 下一班验完十二人间。
        relocation.record_verification(self.conn, {
            "ref": "ver-east-12", "room": "room-12", "building": "东楼",
            "result": "合格", "day": DAY,
        }, "operator")
        gated_final = [e["ref"] for e in roster.active_roster(self.conn, {}, "viewer")["entries"]]
        self.assertIn("loop-4", gated_final)
        self.assertIn("loop-12", gated_final)


class DispatchReceiptTransportTests(NarrativeCase):
    """派工回执经分发层/CLI 重试时的幂等保证。"""

    def seed_minimal_world(self):
        dispatch.invoke("room", {
            "ref": "room-d", "building": "东楼", "seats": 4,
        }, "operator", self.path)
        dispatch.invoke("loop", {
            "ref": "loop-d", "room_key": "room-d", "protocol": "IEC60118",
            "signal": 88, "rooms": "room-d",
        }, "operator", self.path)
        dispatch.invoke("move-room", {
            "ref": "move-d", "room": "room-d", "loop": "loop-d",
            "from_building": "西楼", "to_building": "东楼", "day": DAY,
        }, "operator", self.path)

    def test_dispatcher_request_key_retry_is_single_dispatch(self):
        self.seed_minimal_world()
        body = {"loop": "loop-d", "day": DAY, "shift": "本班"}
        first = dispatch.invoke("dispatch-verification", body, "operator",
                                self.path, request_key="receipt-key-1")
        second = dispatch.invoke("dispatch-verification", body, "operator",
                                  self.path, request_key="receipt-key-1")
        self.assertEqual(first["ref"], second["ref"])
        self.assertEqual(len(self.dispatch_rows("loop-d")), 1)
        found = relocation.dispatch_by_loop(self.conn, {"loop": "loop-d"}, "operator")
        self.assertEqual(found["room_ref"], "room-d")
        self.assertEqual(found["shift"], "本班")

        # 同一幂等键配不同 body 必须被拒绝。
        with self.assertRaises(BusinessError) as failure:
            dispatch.invoke("dispatch-verification",
                            {**body, "shift": "下一班"}, "operator",
                            self.path, request_key="receipt-key-1")
        self.assertIn("different body", str(failure.exception))
        self.assertEqual(len(self.dispatch_rows("loop-d")), 1)

    def test_cli_retry_with_request_key(self):
        self.seed_minimal_world()
        body = json.dumps({"loop": "loop-d", "day": DAY, "shift": "本班"},
                          ensure_ascii=False)
        argv = ["--database", str(self.path), "call", "dispatch-verification",
                "--body", body, "--role", "operator", "--request-key", "cli-key-1"]
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code1 = app_module.main(argv)
        payload1 = json.loads(stdout.getvalue())
        self.assertEqual(code1, 0)
        self.assertIn("ref", payload1)

        stdout2 = io.StringIO()
        with redirect_stdout(stdout2):
            code2 = app_module.main(argv)
        payload2 = json.loads(stdout2.getvalue())
        self.assertEqual(code2, 0)
        self.assertEqual(payload1["ref"], payload2["ref"])
        self.assertEqual(len(self.dispatch_rows("loop-d")), 1)


class RosterPerformanceTests(NarrativeCase):
    """段落三：64 条环路，40 次点名至少 38 次在 8ms 内拿到整份名单。"""

    def test_full_roster_latency_budget(self):
        for index in range(1, 65):
            room_ref = f"room-perf-{index:03d}"
            loop_ref = f"loop-perf-{index:03d}"
            rooms.apply(self.conn, {
                "ref": room_ref,
                "building": "东楼" if index <= 2 else "西楼",
                "seats": 4 + index % 9,
            }, "operator")
            loops.apply(self.conn, {
                "ref": loop_ref, "room_key": room_ref,
                "protocol": "IEC60118", "signal": 70 + index % 30,
                "rooms": room_ref,
            }, "operator")
        # 刚搬完两间（四人间与十二人间）。
        relocation.record_move(self.conn, {
            "ref": "move-perf-1", "room": "room-perf-001", "loop": "loop-perf-001",
            "from_building": "西楼", "to_building": "东楼", "day": DAY,
            "shift_start": "08:00", "seats": 4,
        }, "operator")
        relocation.record_move(self.conn, {
            "ref": "move-perf-2", "room": "room-perf-002", "loop": "loop-perf-002",
            "from_building": "西楼", "to_building": "东楼", "day": DAY,
            "shift_start": "09:00", "seats": 12,
        }, "operator")
        self.commit()
        roster.clear_cache()

        # 正确性：整份名单 64 条，一次不缺。
        snapshot = roster.roster(self.conn, {}, "viewer")
        self.assertEqual(len(snapshot["entries"]), 64)
        self.assertEqual(snapshot["total"], 64)

        latencies = []
        for _ in range(40):
            started = time.perf_counter()
            result = roster.roster(self.conn, {}, "viewer")
            latencies.append((time.perf_counter() - started) * 1000.0)
            self.assertEqual(len(result["entries"]), 64)

        fast = sum(latency < 8.0 for latency in latencies)
        self.assertGreaterEqual(fast, 38,
                                msg=f"only {fast}/40 roster calls under 8ms: {latencies}")
        self.assertLess(sorted(latencies)[20], 8.0)

        # 命令表入口同样可用，且 viewer 角色有权限。
        handler, roles = dispatch.operations()["roster"]
        self.assertIn("viewer", roles)
        handler(self.conn, {}, "viewer")
        for name in ("roster", "roll-call", "list-roster", "in-use-roster",
                     "dispatch-verification", "inspect-dispatch", "room-status"):
            self.assertIn(name, dispatch.operations())


if __name__ == "__main__":
    unittest.main()
