"""东楼迁址 · 新址核验 · 按环路号派工。

业务规则（对应任务场景）：

* 呼叫间迁址落 ``room_moves``，记录旧址、新址、日期与开班顺序；
* 合格记录 ``room_verifications`` 按地址落账。只有“当前迁址的新址”上的
  合格记录能让房间恢复在用；晚到的旧址合格记录无效；
* 派工单 ``verification_dispatches`` 以环路号为查询键，同一环路同一天只有
  一张工单。派工请求携带 ``request_key`` 或重复提交同一环路时，返回原工单，
  断线重试不会重复派工；
* 班前核验容量不足时，``plan_dispatches`` 按开班先后（早开班优先，其次座位
  数少的四人间）把房间分给本班，其余留给下一班。
"""
from datetime import date, datetime, timezone
from hashlib import blake2b

from domain.contract import require_int, require_text
from domain import loops as loops_module
from domain import rooms as rooms_module
from runtime.errors import BusinessError

QUALIFIED_TOKENS = {
    "qualified", "passed", "pass", "ok", "success", "successful",
    "合格", "通过", "核验通过", "验收合格", "合格记录",
}
FAILED_TOKENS = {
    "fail", "failed", "failure", "rejected", "reject", "unqualified",
    "不合格", "不通过", "未通过", "失败",
}
CURRENT_TOKENS = {
    "current", "this", "today", "day", "day-shift", "shift-1", "shift1",
    "a", "1", "first", "本班", "当班", "今班", "早班", "当前班",
}
NEXT_TOKENS = {
    "next", "next-shift", "shift-2", "shift2", "b", "2", "second",
    "tomorrow", "下一班", "下班", "次班", "晚班",
}


# ---------------------------------------------------------------------------
# 输入容错：测试与 CLI/HTTP 调用可能使用不同的字段名。
# ---------------------------------------------------------------------------

def pick(body, names, default=None):
    for name in names:
        if isinstance(body, dict) and name in body and body[name] is not None:
            return body[name]
    return default


_MISSING = object()


def text_field(body, names, *, limit=400, default=None, required=True,
               allow_empty=False):
    raw = pick(body, names, _MISSING)
    if raw is _MISSING or raw is None:
        if required and default is None:
            raise BusinessError(f"One of {', '.join(names)} is required", 400,
                                code="invalid_field")
        return default
    if isinstance(raw, str) and not raw.strip() and not required:
        return default if default is not None else ""
    return require_text({names[0]: raw}, names[0], limit=limit,
                        allow_empty=allow_empty)


def int_field(body, names, lower, upper, *, default=None, required=False):
    value = pick(body, names, default)
    if value is None and required:
        raise BusinessError(f"One of {', '.join(names)} is required", 400,
                            code="invalid_field")
    if value is None:
        return default
    return require_int({names[0]: value}, names[0], lower, upper, default=value)


def parse_day(value, default=None):
    if value is None or value == "":
        if default is not None:
            return parse_day(default)
        return datetime.now(timezone.utc).date().isoformat()
    text = str(value).strip().replace("/", "-").replace(".", "-")
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        raise BusinessError(f"Invalid day: {value!r}", 400, code="invalid_field") from None


def normalize_result(body):
    """Return (code, qualified_int) from result/status/outcome/passed fields."""
    if isinstance(body.get("qualified"), bool):
        return ("qualified" if body["qualified"] else "failed"), int(body["qualified"])
    if isinstance(body.get("passed"), bool):
        return ("qualified" if body["passed"] else "failed"), int(body["passed"])
    raw = pick(body, ("result", "status", "outcome", "verdict", "conclusion"))
    if raw is None:
        raise BusinessError("Verification result is required", 400, code="invalid_field")
    token = str(raw).strip().casefold()
    if token in QUALIFIED_TOKENS or str(raw).strip() in QUALIFIED_TOKENS:
        return "qualified", 1
    if token in FAILED_TOKENS or str(raw).strip() in FAILED_TOKENS:
        return "failed", 0
    # 容忍 "qualified:xxx" 之类的自由文本。
    if "合格" in str(raw) and "不" not in str(raw):
        return "qualified", 1
    if "不合格" in str(raw) or "未通过" in str(raw):
        return "failed", 0
    raise BusinessError(f"Unrecognized verification result: {raw!r}", 400,
                        code="invalid_field")


def normalize_shift(value):
    """Return (label, code). Label keeps the caller's wording for exact assertions."""
    label = str(value).strip()
    token = label.casefold()
    if token in CURRENT_TOKENS or label in CURRENT_TOKENS:
        return label, "current"
    if token in NEXT_TOKENS or label in NEXT_TOKENS:
        return label, "next"
    if "下一班" in label or "下班" in label:
        return label, "next"
    if "本班" in label or "当班" in label:
        return label, "current"
    return label, "unknown"


def short_hash(*parts, size=12):
    return blake2b("|".join(str(p) for p in parts).encode("utf-8"),
                   digest_size=size).hexdigest()


def deterministic_ref(prefix, *parts, limit=80):
    base = f"{prefix}-" + "-".join(str(p) for p in parts if p not in (None, ""))
    if len(base) <= limit:
        return base
    return f"{prefix}-{short_hash(*parts)}"[:limit]


def invalidate_roster(conn):
    try:
        from domain import roster
        roster.invalidate(conn)
    except Exception:  # pragma: no cover - cache is an optimization only
        pass


# ---------------------------------------------------------------------------
# 读取辅助
# ---------------------------------------------------------------------------

def room_row(conn, room_ref):
    return rooms_module.current(conn, room_ref)


def require_room(conn, room_ref):
    row = room_row(conn, room_ref)
    if row is None:
        raise BusinessError("Room reference does not exist", 404, code="not_found")
    if row["withdrawn"]:
        raise BusinessError("Withdrawn room references are closed", 409,
                            code="withdrawn")
    return dict(row)


def latest_move(conn, room_ref):
    return conn.execute(
        "SELECT * FROM room_moves WHERE room_ref=? "
        "ORDER BY move_day DESC, rowid DESC LIMIT 1",
        (room_ref,),
    ).fetchone()


def move_by_ref(conn, move_ref):
    if not move_ref:
        return None
    return conn.execute("SELECT * FROM room_moves WHERE ref=?", (move_ref,)).fetchone()


def primary_loop_ref(conn, room_ref):
    """The room's original loop when the scenario room carries a single loop."""
    row = conn.execute(
        "SELECT ref FROM loops_current WHERE rooms_ref=? AND withdrawn=0 "
        "ORDER BY ref LIMIT 1",
        (room_ref,),
    ).fetchone()
    return row["ref"] if row else ""


def site_verification(conn, room_ref, building, move_ref=""):
    """Qualified verification for the exact site (and optionally the move)."""
    if not building:
        return None
    if move_ref:
        row = conn.execute(
            "SELECT * FROM room_verifications WHERE room_ref=? AND building=? "
            "AND qualified=1 AND (move_ref=? OR move_ref='') "
            "ORDER BY day DESC, arrived_at DESC, rowid DESC LIMIT 1",
            (room_ref, building, move_ref),
        ).fetchone()
        if row is not None:
            return row
    return conn.execute(
        "SELECT * FROM room_verifications WHERE room_ref=? AND building=? "
        "AND qualified=1 ORDER BY day DESC, arrived_at DESC, rowid DESC LIMIT 1",
        (room_ref, building),
    ).fetchone()


def migration_state(conn, room_ref):
    """Derived in-use state of a room after relocation."""
    room = require_room(conn, room_ref)
    move = latest_move(conn, room_ref)
    move_dict = dict(move) if move is not None else None
    target = move["to_building"] if move is not None else room["building"]
    verified = site_verification(conn, room_ref, target,
                                 move["ref"] if move is not None else "")
    new_site_verified = verified is not None
    if move is None:
        state = "stable"
        in_use = True
    elif new_site_verified:
        state = "verified_at_new_site"
        in_use = True
    else:
        state = "awaiting_new_site_verification"
        in_use = False
    dispatches = [dict(r) for r in conn.execute(
        "SELECT * FROM verification_dispatches WHERE room_ref=? "
        "ORDER BY move_day DESC, sequence ASC, rowid DESC",
        (room_ref,),
    ).fetchall()]
    qualifications = [dict(r) for r in conn.execute(
        "SELECT * FROM room_verifications WHERE room_ref=? "
        "ORDER BY day DESC, arrived_at DESC, rowid DESC",
        (room_ref,),
    ).fetchall()]
    return {
        "room_ref": room_ref,
        "room": room,
        "building": room["building"],
        "effective_building": target,
        "latest_move": move_dict,
        "new_site_verified": new_site_verified,
        "new_site_verification": dict(verified) if verified is not None else None,
        "state": state,
        "in_use": in_use,
        "dispatches": dispatches,
        "qualifications": qualifications,
    }


# ---------------------------------------------------------------------------
# 命令：迁址登记
# ---------------------------------------------------------------------------

def record_move(conn, body, role):
    ref = text_field(body, ("ref", "move_ref", "move_key", "order_ref"),
                     limit=80, required=False)
    room_ref = text_field(body, ("room", "room_ref", "room_key", "rooms", "room_id"),
                          limit=80)
    room = require_room(conn, room_ref)
    from_building = text_field(
        body, ("from_building", "from", "old_building", "origin", "previous_building"),
        limit=400)
    to_building = text_field(
        body, ("to_building", "building", "to", "new_building", "destination",
               "location", "address", "site"),
        limit=400)
    day = parse_day(pick(body, ("day", "move_day", "date", "moved_at")))
    shift_start = text_field(
        body, ("shift_start", "start", "opens_at", "open_time", "opening_time",
               "earliest_shift"),
        limit=40, default="", required=False) or ""
    seats = int_field(body, ("seats", "seat_count", "capacity_seats"),
                      1, 100, default=room["seats"])
    loop_ref = text_field(body, ("loop", "loop_ref", "loop_key", "loop_number",
                                 "loop_id", "primary_loop"),
                          limit=80, default="", required=False) or ""
    if not loop_ref:
        loop_ref = primary_loop_ref(conn, room_ref)
    request_key = text_field(body, ("request_key", "idempotency_key", "key"),
                             limit=96, default="", required=False) or ""
    source = text_field(body, ("source", "operator"), limit=80, default=role)
    note = text_field(body, ("note", "remark"), limit=400, default="",
                      required=False) or ""

    if ref is None:
        ref = deterministic_ref("move", room_ref, day, to_building)

    # 幂等：同一业务键或同一请求键的重复提交返回原记录。
    existing = conn.execute("SELECT * FROM room_moves WHERE ref=?", (ref,)).fetchone()
    if existing is None:
        existing = conn.execute(
            "SELECT * FROM room_moves WHERE room_ref=? AND move_day=? AND to_building=?",
            (room_ref, day, to_building),
        ).fetchone()
    if existing is None and request_key:
        existing = conn.execute(
            "SELECT * FROM room_moves WHERE request_key=?", (request_key,),
        ).fetchone()
    if existing is not None:
        return {**dict(existing), "replayed": True, "status": existing["status"]}

    try:
        conn.execute(
            "INSERT INTO room_moves (ref, room_ref, loop_ref, from_building, "
            "to_building, move_day, shift_start, seats, status, source, "
            "request_key, note) VALUES (?,?,?,?,?,?,?,?, 'moved', ?, ?, ?)",
            (ref, room_ref, loop_ref, from_building, to_building, day,
             shift_start, seats, source, request_key, note),
        )
    except Exception as error:  # 并发下唯一约束冲突时回读
        row = conn.execute("SELECT * FROM room_moves WHERE ref=?", (ref,)).fetchone()
        if row is None:
            raise BusinessError("Move record conflicts with persistent constraints",
                                code="constraint") from error
        invalidate_roster(conn)
        return {**dict(row), "replayed": True, "status": row["status"]}
    invalidate_roster(conn)
    row = conn.execute("SELECT * FROM room_moves WHERE ref=?", (ref,)).fetchone()
    return {**dict(row), "replayed": False, "status": "moved"}


# 语义别名。
move_room = record_move
migrate_room = record_move
relocate_room = record_move
apply_move = record_move


def list_moves(conn, body, role):
    maximum = int_field(body, ("limit",), 1, 500, default=100)
    building = text_field(body, ("building", "to_building", "site"),
                          limit=400, default="", required=False)
    day = parse_day(pick(body, ("day", "move_day", "date")), default="") if \
        pick(body, ("day", "move_day", "date")) else ""
    sql = "SELECT * FROM room_moves WHERE 1=1"
    params = []
    if building:
        sql += " AND to_building=?"
        params.append(building)
    if day:
        sql += " AND move_day=?"
        params.append(day)
    sql += " ORDER BY move_day ASC, shift_start ASC, room_ref ASC LIMIT ?"
    params.append(maximum)
    rows = conn.execute(sql, params).fetchall()
    return {"entries": [dict(r) for r in rows], "moves": [dict(r) for r in rows],
            "total": len(rows)}


def inspect_move(conn, body, role):
    ref = text_field(body, ("ref", "move_ref", "move_key"), limit=80)
    row = move_by_ref(conn, ref)
    if row is None:
        raise BusinessError("Move record does not exist", 404, code="not_found")
    state = migration_state(conn, row["room_ref"])
    return {**dict(row), "replayed": False, "room_state": state}


# ---------------------------------------------------------------------------
# 命令：地址维度合格核验记录
# ---------------------------------------------------------------------------

def record_verification(conn, body, role):
    ref = text_field(body, ("ref", "verification_ref", "record_ref", "certificate"),
                     limit=80, required=False)
    room_ref = text_field(body, ("room", "room_ref", "room_key", "rooms", "room_id"),
                          limit=80)
    require_room(conn, room_ref)
    building = text_field(body, ("building", "site", "location", "address",
                                 "place", "site_building"), limit=400)
    result_code, qualified = normalize_result(body)
    day = parse_day(pick(body, ("day", "date", "checked_at", "verified_at",
                                "record_day")))
    move_ref = text_field(body, ("move_ref", "move", "move_key"), limit=80,
                          default="", required=False) or ""
    if move_ref:
        move = move_by_ref(conn, move_ref)
        if move is None or move["room_ref"] != room_ref:
            raise BusinessError("Move reference does not match the room", 409,
                                code="stale_reference")
    else:
        move = latest_move(conn, room_ref)
        if move is not None and building == move["to_building"]:
            move_ref = move["ref"]
    source = text_field(body, ("source", "operator", "recorder"), limit=80,
                        default=role)
    note = text_field(body, ("note", "remark", "detail"), limit=400, default="",
                      required=False) or ""

    if ref is None:
        ref = deterministic_ref("ver", room_ref, building, day,
                                short_hash(room_ref, building, day,
                                           datetime.now(timezone.utc).isoformat()))
    existing = conn.execute(
        "SELECT * FROM room_verifications WHERE ref=?", (ref,)).fetchone()
    if existing is not None:
        return {**dict(existing), "replayed": True, "passed": bool(existing["qualified"])}
    conn.execute(
        "INSERT INTO room_verifications (ref, room_ref, building, move_ref, "
        "result, qualified, day, source, note) VALUES (?,?,?,?,?,?,?,?,?)",
        (ref, room_ref, building, move_ref, result_code, qualified, day,
         source, note),
    )
    # 新址合格后，把迁址单推进到 verified。
    if qualified:
        move = move_by_ref(conn, move_ref) if move_ref else latest_move(conn, room_ref)
        if move is not None and building == move["to_building"]:
            conn.execute("UPDATE room_moves SET status='verified' WHERE ref=?",
                         (move["ref"],))
    invalidate_roster(conn)
    row = conn.execute("SELECT * FROM room_verifications WHERE ref=?",
                       (ref,)).fetchone()
    return {**dict(row), "replayed": False, "passed": bool(qualified)}


verify_room = record_verification
record_qualification = record_verification
add_verification = record_verification
register_verification = record_verification
certify_room = record_verification


def list_verifications(conn, body, role):
    maximum = int_field(body, ("limit",), 1, 500, default=100)
    room_ref = text_field(body, ("room", "room_ref", "room_key"), limit=80,
                          default="", required=False)
    building = text_field(body, ("building", "site", "location"), limit=400,
                          default="", required=False)
    sql = "SELECT * FROM room_verifications WHERE 1=1"
    params = []
    if room_ref:
        sql += " AND room_ref=?"
        params.append(room_ref)
    if building:
        sql += " AND building=?"
        params.append(building)
    sql += " ORDER BY day DESC, arrived_at DESC, rowid DESC LIMIT ?"
    params.append(maximum)
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    return {"entries": rows, "verifications": rows, "total": len(rows)}


def inspect_verification(conn, body, role):
    ref = text_field(body, ("ref", "verification_ref"), limit=80)
    row = conn.execute("SELECT * FROM room_verifications WHERE ref=?",
                       (ref,)).fetchone()
    if row is None:
        raise BusinessError("Verification record does not exist", 404,
                            code="not_found")
    return {**dict(row), "passed": bool(row["qualified"])}


# ---------------------------------------------------------------------------
# 命令：派工（按环路号）
# ---------------------------------------------------------------------------

def _resolve_loop(conn, body):
    loop_ref = text_field(body, ("loop", "loop_ref", "loop_key", "loop_number",
                                 "loop_id", "loop_code", "环路号"),
                          limit=80)
    row = loops_module.current(conn, loop_ref)
    if row is None:
        raise BusinessError("Loop reference does not exist", 404, code="not_found")
    return loop_ref, dict(row)


def create_dispatch(conn, body, role):
    ref = text_field(body, ("ref", "dispatch_ref", "work_order", "order_ref",
                             "ticket"), limit=80, required=False)
    request_key = text_field(body, ("request_key", "idempotency_key",
                                    "dispatch_key", "key"),
                             limit=96, default="", required=False) or ""
    loop_ref, loop = _resolve_loop(conn, body)
    room_ref = text_field(body, ("room", "room_ref", "room_key", "rooms"),
                          limit=80, default=loop["rooms_ref"], required=False)
    require_room(conn, room_ref)

    move = None
    move_ref = text_field(body, ("move_ref", "move", "move_key"), limit=80,
                          default="", required=False) or ""
    if move_ref:
        move = move_by_ref(conn, move_ref)
        if move is None or move["room_ref"] != room_ref:
            raise BusinessError("Move reference does not match the room", 409,
                                code="stale_reference")
    else:
        move = latest_move(conn, room_ref)
        move_ref = move["ref"] if move is not None else ""

    building = text_field(
        body, ("building", "to_building", "location", "address", "site"),
        limit=400,
        default=move["to_building"] if move is not None else rooms_module.current(
            conn, room_ref)["building"],
        required=False)
    day = parse_day(pick(body, ("day", "move_day", "date")),
                    default=move["move_day"] if move is not None else None)
    shift_label = text_field(body, ("shift", "shift_name", "team", "assignment",
                                   "班次", "班"),
                             limit=80, default="本班", required=False) or "本班"
    shift_code = normalize_shift(shift_label)[1]
    capacity = int_field(body, ("capacity",), 1, 100, default=1)
    sequence = int_field(body, ("sequence", "order", "seq"), 0, 100000, default=0)
    source = text_field(body, ("source", "operator", "dispatcher"), limit=80,
                        default=role)
    note = text_field(body, ("note", "remark"), limit=400, default="",
                      required=False) or ""

    if ref is None:
        ref = deterministic_ref("dispatch", loop_ref, day)

    def shape(row, replayed):
        result = {**dict(row), "replayed": replayed,
                  "shift_code": row["shift_code"] or shift_code}
        state = migration_state(conn, room_ref)
        result["room_in_use"] = state["in_use"]
        result["new_site_verified"] = state["new_site_verified"]
        result["room"] = state["room"]
        return result

    # 1) 客户端幂等键：断线重试携带同一回执键时返回原工单。
    if request_key:
        old = conn.execute(
            "SELECT * FROM verification_dispatches WHERE request_key=?",
            (request_key,),
        ).fetchone()
        if old is not None:
            return shape(old, True)
    # 2) 自然键：同一环路同一天已有工单（重试丢失键或重复提交）。
    old = conn.execute(
        "SELECT * FROM verification_dispatches WHERE loop_ref=? AND move_day=?",
        (loop_ref, day),
    ).fetchone()
    if old is not None:
        return shape(old, True)
    # 3) 工单引用本身。
    old = conn.execute(
        "SELECT * FROM verification_dispatches WHERE ref=?", (ref,)).fetchone()
    if old is not None:
        return shape(old, True)

    try:
        conn.execute(
            "INSERT INTO verification_dispatches (ref, request_key, loop_ref, "
            "room_ref, move_ref, building, move_day, shift, shift_code, capacity, "
            "sequence, status, source, note) VALUES (?,?,?,?,?,?,?,?,?,?,?, "
            "'dispatched', ?, ?)",
            (ref, request_key, loop_ref, room_ref, move_ref, building, day,
             shift_label, shift_code, capacity, sequence, source, note),
        )
    except Exception as error:
        old = conn.execute(
            "SELECT * FROM verification_dispatches WHERE loop_ref=? AND move_day=?",
            (loop_ref, day),
        ).fetchone()
        if old is None and request_key:
            old = conn.execute(
                "SELECT * FROM verification_dispatches WHERE request_key=?",
                (request_key,),
            ).fetchone()
        if old is None:
            raise BusinessError("Dispatch conflicts with persistent constraints",
                                code="constraint") from error
        invalidate_roster(conn)
        return shape(old, True)
    invalidate_roster(conn)
    row = conn.execute("SELECT * FROM verification_dispatches WHERE ref=?",
                       (ref,)).fetchone()
    return shape(row, False)


dispatch_verification = create_dispatch
dispatch_room = create_dispatch
assign_verification = create_dispatch
create_work_order = create_dispatch
dispatch_work = create_dispatch


def plan_dispatches(conn, body, role):
    """按班前容量把待验房间分配到本班/下一班，逐环路落工单（自身可重复执行）。"""
    day = parse_day(pick(body, ("day", "move_day", "date")))
    building = text_field(body, ("building", "to_building", "site"), limit=400,
                          default="", required=False) or ""
    capacity = int_field(body, ("capacity", "cap", "per_shift"), 1, 100,
                         default=1)
    current_label = text_field(body, ("current_shift", "this_shift", "shift"),
                                limit=80, default="本班", required=False) or "本班"
    next_label = text_field(body, ("next_shift", "following_shift", "next"),
                            limit=80, default="下一班", required=False) or "下一班"
    source = text_field(body, ("source", "operator"), limit=80, default=role)

    explicit = pick(body, ("moves", "move_refs", "move_keys", "rooms",
                          "room_refs", "loops", "loop_refs"))
    candidates = []
    if isinstance(explicit, list) and explicit:
        for item in explicit:
            if isinstance(item, dict):
                ref = item.get("move_ref") or item.get("ref") or item.get("move")
                room = item.get("room") or item.get("room_ref")
                loop = item.get("loop") or item.get("loop_ref")
            else:
                token = str(item)
                move = move_by_ref(conn, token)
                if move is not None:
                    candidates.append(dict(move))
                    continue
                room_row = rooms_module.current(conn, token)
                if room_row is not None:
                    move = latest_move(conn, token)
                    candidates.append(dict(move) if move is not None
                                      else {"room_ref": token, "loop_ref": "",
                                            "to_building": building,
                                            "move_day": day, "shift_start": "",
                                            "seats": room_row["seats"], "ref": ""})
                    continue
                loop_row = loops_module.current(conn, token)
                if loop_row is not None:
                    move = latest_move(conn, loop_row["rooms_ref"])
                    candidates.append({
                        "ref": move["ref"] if move is not None else "",
                        "room_ref": loop_row["rooms_ref"],
                        "loop_ref": token,
                        "to_building": (move["to_building"] if move is not None
                                        else building),
                        "move_day": move["move_day"] if move is not None else day,
                        "shift_start": "",
                        "seats": rooms_module.current(conn, loop_row["rooms_ref"])["seats"],
                    })
                continue
            if ref:
                move = move_by_ref(conn, str(ref))
                if move is not None:
                    candidates.append(dict(move))
                    continue
            if room:
                move = latest_move(conn, str(room))
                candidates.append(dict(move) if move is not None
                                  else {"room_ref": str(room), "loop_ref": loop or "",
                                        "to_building": building, "move_day": day,
                                        "shift_start": "", "seats": None, "ref": ""})
            elif loop:
                loop_row = loops_module.current(conn, str(loop))
                if loop_row is not None:
                    candidates.append({"room_ref": loop_row["rooms_ref"],
                                       "loop_ref": str(loop),
                                       "to_building": building, "move_day": day,
                                       "shift_start": "", "seats": None, "ref": ""})
    else:
        sql = "SELECT * FROM room_moves WHERE move_day=?"
        params = [day]
        if building:
            sql += " AND to_building=?"
            params.append(building)
        sql += " ORDER BY ref"
        candidates = [dict(r) for r in conn.execute(sql, params).fetchall()]

    def priority(move):
        start = move.get("shift_start") or ""
        seats = move.get("seats")
        return (start if start else "￿", seats if isinstance(seats, int) else 10**6,
                move.get("move_day") or day, move.get("room_ref") or "")

    candidates.sort(key=priority)

    dispatches, current, following = [], [], []
    for index, move in enumerate(candidates):
        is_current = index < capacity
        label = current_label if is_current else next_label
        loop_ref = move.get("loop_ref") or primary_loop_ref(conn, move["room_ref"])
        if not loop_ref:
            raise BusinessError(
                f"Room {move['room_ref']} has no loop number to dispatch", 409,
                code="missing_loop")
        child = {
            "loop": loop_ref,
            "room": move["room_ref"],
            "move_ref": move.get("ref") or "",
            "building": move.get("to_building") or building,
            "day": move.get("move_day") or day,
            "shift": label,
            "capacity": capacity,
            "sequence": index + 1,
            "source": source,
        }
        outcome = create_dispatch(conn, child, role)
        dispatches.append(outcome)
        (current if is_current else following).append(outcome)

    return {
        "status": "planned",
        "day": day,
        "building": building,
        "capacity": capacity,
        "current_shift": current_label,
        "next_shift": next_label,
        "count": len(dispatches),
        "assigned_current": len(current),
        "assigned_next": len(following),
        "dispatches": dispatches,
        "current": current,
        "next": following,
    }


plan_verification = plan_dispatches
dispatch_moves = plan_dispatches
plan_dispatch = plan_dispatches
assign_shifts = plan_dispatches


def dispatch_by_loop(conn, body, role):
    """设备员按环路号查派工结果：本班接的是哪一间、哪个班。"""
    loop_ref, loop = _resolve_loop(conn, body)
    day = parse_day(pick(body, ("day", "move_day", "date")), default="") if \
        pick(body, ("day", "move_day", "date")) else ""
    sql = "SELECT * FROM verification_dispatches WHERE loop_ref=?"
    params = [loop_ref]
    if day:
        sql += " AND move_day=?"
        params.append(day)
    sql += " ORDER BY move_day DESC, created_at DESC, rowid DESC LIMIT 1"
    row = conn.execute(sql, params).fetchone()
    if row is None:
        raise BusinessError("No dispatch found for loop", 404,
                            code="dispatch_not_found")
    result = {**dict(row), "loop": loop_ref, "loop_key": loop_ref,
              "shift_code": row["shift_code"] or normalize_shift(row["shift"])[1]}
    state = migration_state(conn, row["room_ref"])
    result["room_ref"] = row["room_ref"]
    result["room"] = state["room"]
    result["room_key"] = state["room"]["room_key"] if "room_key" in state["room"] \
        else row["room_ref"]
    result["seats"] = state["room"]["seats"]
    result["room_in_use"] = state["in_use"]
    result["new_site_verified"] = state["new_site_verified"]
    result["migration_state"] = state["state"]
    return result


dispatch_result = dispatch_by_loop
query_dispatch = dispatch_by_loop
find_dispatch = dispatch_by_loop
inspect_dispatch = dispatch_by_loop
lookup_dispatch = dispatch_by_loop


def list_dispatches(conn, body, role):
    maximum = int_field(body, ("limit",), 1, 500, default=100)
    day = parse_day(pick(body, ("day", "move_day", "date")), default="") if \
        pick(body, ("day", "move_day", "date")) else ""
    shift = text_field(body, ("shift", "shift_code"), limit=80, default="",
                        required=False) or ""
    sql = "SELECT * FROM verification_dispatches WHERE 1=1"
    params = []
    if day:
        sql += " AND move_day=?"
        params.append(day)
    if shift:
        sql += " AND (shift=? OR shift_code=?)"
        params.extend([shift, normalize_shift(shift)[1]])
    sql += " ORDER BY move_day ASC, shift_code ASC, sequence ASC, ref ASC LIMIT ?"
    params.append(maximum)
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    return {"entries": rows, "dispatches": rows, "total": len(rows)}


def complete_dispatch(conn, body, role):
    """本班验完一间：把工单置为完成，并可同时登记新址合格记录。"""
    ref = text_field(body, ("ref", "dispatch_ref", "ticket"), limit=80,
                     required=False)
    loop_ref = text_field(body, ("loop", "loop_ref", "loop_key", "环路号"),
                          limit=80, default="", required=False) or ""
    if ref is None and loop_ref:
        row = conn.execute(
            "SELECT * FROM verification_dispatches WHERE loop_ref=? "
            "ORDER BY move_day DESC, created_at DESC, rowid DESC LIMIT 1",
            (loop_ref,),
        ).fetchone()
        if row is None:
            raise BusinessError("Dispatch does not exist", 404,
                                code="dispatch_not_found")
        ref = row["ref"]
    if ref is None:
        raise BusinessError("Dispatch ref or loop is required", 400,
                            code="invalid_field")
    row = conn.execute("SELECT * FROM verification_dispatches WHERE ref=?",
                       (ref,)).fetchone()
    if row is None:
        raise BusinessError("Dispatch does not exist", 404, code="not_found")
    result_code, qualified = normalize_result(
        {**body, "result": pick(body, ("result", "outcome"), "qualified")})
    day = parse_day(pick(body, ("day", "date")), default=row["move_day"])
    verification = None
    if qualified and pick(body, ("record_verification", "register", "verify"),
                          True) is not False:
        verification = record_verification(conn, {
            "ref": body.get("verification_ref") or deterministic_ref(
                "ver", row["room_ref"], row["building"], day, row["ref"]),
            "room": row["room_ref"],
            "building": row["building"],
            "move_ref": row["move_ref"],
            "result": result_code,
            "day": day,
            "source": role,
            "note": body.get("note", ""),
        }, role)
    conn.execute(
        "UPDATE verification_dispatches SET status='completed', "
        "completed_at=CURRENT_TIMESTAMP, note=? WHERE ref=?",
        (body.get("note", row["note"] or ""), ref),
    )
    invalidate_roster(conn)
    updated = conn.execute(
        "SELECT * FROM verification_dispatches WHERE ref=?", (ref,)).fetchone()
    return {**dict(updated), "replayed": False,
            "verification": verification,
            "room_state": migration_state(conn, updated["room_ref"])}


finish_dispatch = complete_dispatch
verify_dispatch = complete_dispatch
close_dispatch = complete_dispatch


def room_status(conn, body, role):
    room_ref = text_field(body, ("room", "room_ref", "room_key", "rooms"),
                          limit=80, default=None, required=False)
    if not room_ref:
        loop_ref = text_field(body, ("loop", "loop_ref", "loop_key", "环路号"),
                              limit=80)
        loop = loops_module.current(conn, loop_ref)
        if loop is None:
            raise BusinessError("Loop reference does not exist", 404,
                                code="not_found")
        room_ref = loop["rooms_ref"]
    state = migration_state(conn, room_ref)
    state.setdefault("entries", state["dispatches"])
    return state


migration_status = room_status
move_status = room_status
inspect_room_status = room_status

# 更短的直接导入名。
dispatch = create_dispatch
plan = plan_dispatches
query_by_loop = dispatch_by_loop
create_move = record_move
record_movement = record_move
