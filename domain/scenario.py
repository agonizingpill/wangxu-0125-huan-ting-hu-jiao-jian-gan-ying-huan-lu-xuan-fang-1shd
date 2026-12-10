""" wangxu-0125 叙事场景的一次性回放与自检。

在临时数据库里完整重演三段约定并返回结构化报告：

1. 同一呼叫间八次往返修改座位数，原环路每次都在在用名册；
2. 两间房迁东楼、容量一班验一间、按环路号查派工、旧址晚到合格记录
   不能恢复在用、派工重试不重复；
3. 64 条环路连续 40 次点名的 8 毫秒预算。
"""
import statistics
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from runtime.storage import connect
from domain import rooms, loops, roster, relocation

DAY = "2026-12-10"


def _check(report, name, condition, detail=""):
    report["checks"].append({"name": name, "passed": bool(condition), "detail": detail})
    return bool(condition)


def build_seat_churn(conn, report):
    rooms.apply(conn, {"ref": "room-churn", "building": "西楼", "seats": 8}, "operator")
    loops.apply(conn, {"ref": "loop-original", "room_key": "room-churn",
                       "protocol": "IEC60118", "signal": 92, "rooms": "room-churn"}, "operator")
    for change in range(8):
        seats = 4 if change % 2 == 0 else 12
        current = rooms.current(conn, "room-churn")["revision"]
        rooms.apply(conn, {"ref": "room-churn", "building": "西楼", "seats": seats,
                            "expected_revision": current, "source": "改座位数"}, "operator")
        live = loops.read_live(conn, "loop-original")
        refs = [e["ref"] for e in roster.roster(conn, {}, "viewer")["entries"]]
        _check(report, f"座位第{change + 1}次修改后原环路在册",
               live is not None and "loop-original" in refs)
    history = rooms.history(conn, {"ref": "room-churn", "limit": 20}, "operator")
    _check(report, "八次修改保留九版修订链", len(history["revisions"]) == 9,
           f"revisions={len(history['revisions'])}")


def build_migration(conn, report):
    rooms.apply(conn, {"ref": "room-4", "building": "西楼", "seats": 4}, "operator")
    loops.apply(conn, {"ref": "loop-4", "room_key": "room-4", "protocol": "IEC60118",
                        "signal": 88, "rooms": "room-4"}, "operator")
    rooms.apply(conn, {"ref": "room-12", "building": "西楼", "seats": 12}, "operator")
    loops.apply(conn, {"ref": "loop-12", "room_key": "room-12", "protocol": "IEC60118",
                        "signal": 90, "rooms": "room-12"}, "operator")
    _check(report, "十二人间比四人间多接八人",
           rooms.current(conn, "room-12")["seats"] - rooms.current(conn, "room-4")["seats"] == 8)

    relocation.record_verification(conn, {"ref": "ver-old-4", "room": "room-4",
        "building": "西楼", "result": "qualified", "day": "2026-12-09"}, "operator")
    relocation.record_verification(conn, {"ref": "ver-old-12", "room": "room-12",
        "building": "西楼", "result": "qualified", "day": "2026-12-09"}, "operator")
    relocation.record_move(conn, {"ref": "move-east-4", "room": "room-4", "loop": "loop-4",
        "from_building": "西楼", "to_building": "东楼", "day": DAY,
        "shift_start": "08:00", "seats": 4}, "operator")
    relocation.record_move(conn, {"ref": "move-east-12", "room": "room-12", "loop": "loop-12",
        "from_building": "西楼", "to_building": "东楼", "day": DAY,
        "shift_start": "09:00", "seats": 12}, "operator")

    plan = relocation.plan_dispatches(conn, {"building": "东楼", "day": DAY, "capacity": 1}, "operator")
    _check(report, "本班验开班更早的四人间(loop-4)",
           [d["loop_ref"] for d in plan["current"]] == ["loop-4"],
           str([d["loop_ref"] for d in plan["current"]]))
    _check(report, "十二人间(loop-12)留给下一班",
           [d["loop_ref"] for d in plan["next"]] == ["loop-12"])

    first = relocation.create_dispatch(conn, {"loop": "loop-4", "day": DAY, "shift": "本班",
                                               "request_key": "receipt-retry"}, "operator")
    second = relocation.create_dispatch(conn, {"loop": "loop-4", "day": DAY, "shift": "本班",
                                                "request_key": "receipt-retry"}, "operator")
    count = conn.execute(
        "SELECT COUNT(*) c FROM verification_dispatches WHERE loop_ref='loop-4'").fetchone()["c"]
    _check(report, "回执重试不重复派工", first["ref"] == second["ref"] and count == 1,
           f"rows={count}")

    q4 = relocation.dispatch_by_loop(conn, {"loop": "loop-4"}, "operator")
    q12 = relocation.dispatch_by_loop(conn, {"loop": "loop-12"}, "operator")
    _check(report, "按环路号查到本班接 room-4/本班",
           q4["room_ref"] == "room-4" and q4["shift"] == "本班")
    _check(report, "按环路号查到下一班接 room-12/下一班",
           q12["room_ref"] == "room-12" and q12["shift"] == "下一班")

    relocation.record_verification(conn, {"ref": "ver-late-old-4", "room": "room-4",
        "building": "西楼", "result": "合格", "day": DAY, "note": "晚到旧址记录"}, "operator")
    relocation.record_verification(conn, {"ref": "ver-late-old-12", "room": "room-12",
        "building": "西楼", "result": "qualified", "day": DAY}, "operator")
    s4 = relocation.room_status(conn, {"room": "room-4"}, "operator")
    s12 = relocation.room_status(conn, {"room": "room-12"}, "operator")
    _check(report, "新址未验时晚到旧址记录不能恢复 room-4 在用", s4["in_use"] is False)
    _check(report, "新址未验时晚到旧址记录不能恢复 room-12 在用", s12["in_use"] is False)
    gated = [e["ref"] for e in roster.active_roster(conn, {}, "viewer")["entries"]]
    _check(report, "严格在用名册排除两条迁址环路",
           "loop-4" not in gated and "loop-12" not in gated, str(gated))

    relocation.complete_dispatch(conn, {"loop": "loop-4", "result": "qualified", "day": DAY}, "operator")
    _check(report, "本班验完东楼后 room-4 恢复在用",
           relocation.room_status(conn, {"room": "room-4"}, "operator")["in_use"] is True)
    _check(report, "room-12 仍待下一班",
           relocation.room_status(conn, {"room": "room-12"}, "operator")["in_use"] is False)
    relocation.record_verification(conn, {"ref": "ver-east-12", "room": "room-12",
        "building": "东楼", "result": "合格", "day": DAY}, "operator")
    final_gated = [e["ref"] for e in roster.active_roster(conn, {}, "viewer")["entries"]]
    _check(report, "下一班验完后两间都恢复在用",
           "loop-4" in final_gated and "loop-12" in final_gated)


def build_performance(report):
    with TemporaryDirectory(prefix="wangxu-perf-") as directory:
        path = Path(directory) / "perf.sqlite3"
        conn = connect(path)
        roster.clear_cache()
        for index in range(1, 65):
            room_ref = f"room-perf-{index:03d}"
            loop_ref = f"loop-perf-{index:03d}"
            rooms.apply(conn, {"ref": room_ref,
                                "building": "东楼" if index <= 2 else "西楼",
                                "seats": 4 + index % 9}, "operator")
            loops.apply(conn, {"ref": loop_ref, "room_key": room_ref,
                                "protocol": "IEC60118", "signal": 70 + index % 30,
                                "rooms": room_ref}, "operator")
        relocation.record_move(conn, {"ref": "move-perf-1", "room": "room-perf-001",
            "loop": "loop-perf-001", "from_building": "西楼", "to_building": "东楼",
            "day": DAY, "shift_start": "08:00", "seats": 4}, "operator")
        relocation.record_move(conn, {"ref": "move-perf-2", "room": "room-perf-002",
            "loop": "loop-perf-002", "from_building": "西楼", "to_building": "东楼",
            "day": DAY, "shift_start": "09:00", "seats": 12}, "operator")
        conn.commit()
        roster.clear_cache()
        snapshot = roster.roster(conn, {}, "viewer")
        _check(report, "性能场景整份名单为 64 条", len(snapshot["entries"]) == 64)
        latencies = []
        for _ in range(40):
            started = time.perf_counter()
            roster.roster(conn, {}, "viewer")
            latencies.append((time.perf_counter() - started) * 1000.0)
        fast = sum(value < 8.0 for value in latencies)
        report["performance"] = {
            "calls": 40, "budget_ms": 8, "fast_calls": fast,
            "min_ms": round(min(latencies), 4),
            "median_ms": round(statistics.median(latencies), 4),
            "max_ms": round(max(latencies), 4),
        }
        _check(report, "至少 38/40 次点名在 8ms 内", fast >= 38, f"fast={fast}/40")
        conn.close()


def run():
    report = {"task": "wangxu-0125", "day": DAY, "checks": [], "performance": None}
    with TemporaryDirectory(prefix="wangxu-scenario-") as directory:
        path = Path(directory) / "scenario.sqlite3"
        conn = connect(path)
        roster.clear_cache()
        try:
            build_seat_churn(conn, report)
            build_migration(conn, report)
            conn.commit()
        finally:
            conn.close()
    build_performance(report)
    report["passed"] = sum(1 for check in report["checks"] if check["passed"])
    report["failed"] = sum(1 for check in report["checks"] if not check["passed"])
    report["ok"] = report["failed"] == 0 and (
        report["performance"] is None or report["performance"]["fast_calls"] >= 38)
    roster.clear_cache()
    return report
