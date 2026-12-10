"""在用名册 · 全楼感应环路的整名单快速读模型。

三个场景共同依赖这里的读法：

1. 呼叫间登记只改座位数（房间产生新修订）时，原地未动的环路仍然属于该房间，
   名册必须继续查得到原环路 —— 环路存活只看房间引用是否仍有效（未撤回），
   不要求环路登记时钉住的房间修订号等于最新修订；
2. 迁到东楼但新址尚未核验的房间，其环路带 ``in_use=False`` 与
   ``pending_new_site`` 标记；真正的“可在用”过滤由 ``active_roster`` /
   ``scope='in_use'`` 提供，晚到的旧址合格记录不会改变该标记；
3. 全楼 64 条环路时，整份名单走一条连接查询并带进程内版本缓存，连续 40 次
   点名绝大多数在 8 毫秒内返回。任何名册相关写入都会调用 ``invalidate``。
"""
import sqlite3

from runtime.errors import BusinessError

_CACHE = {}   # database key -> (version, tuple[dict, ...])
_VERSIONS = {}


def database_key(conn):
    try:
        row = conn.execute("PRAGMA database_list").fetchone()
    except sqlite3.Error:
        return f"conn:{id(conn)}"
    if row is not None and len(row) > 2 and row[2]:
        return f"file:{row[2]}"
    return f"memory:{id(conn)}"


def invalidate(conn):
    """Drop the cached roster for the database backing ``conn``."""
    key = database_key(conn)
    _VERSIONS[key] = _VERSIONS.get(key, 0) + 1
    _CACHE.pop(key, None)


def clear_cache():
    _CACHE.clear()
    _VERSIONS.clear()


_ROSTER_SQL = """
SELECT
    l.ref                       AS loop_ref,
    l.revision                  AS loop_revision,
    l.withdrawn                 AS loop_withdrawn,
    l.source                    AS loop_source,
    l.recorded_at               AS loop_recorded_at,
    l.room_key                  AS room_key,
    l.rooms_ref                 AS room_ref,
    l.rooms_revision            AS rooms_revision,
    l.protocol                  AS protocol,
    l.signal                    AS signal,
    l.rank                      AS loop_rank,
    l.score                     AS loop_score,
    r.ref                       AS room_ref_2,
    r.revision                  AS room_revision,
    r.withdrawn                 AS room_withdrawn,
    r.building                  AS registered_building,
    r.seats                     AS seats,
    m.ref                       AS move_ref,
    m.from_building             AS from_building,
    m.to_building               AS moved_building,
    m.move_day                  AS move_day,
    m.shift_start               AS shift_start,
    m.status                    AS move_status,
    CASE WHEN m.ref IS NOT NULL AND EXISTS (
            SELECT 1 FROM room_verifications v
            WHERE v.room_ref = l.rooms_ref
              AND v.building = m.to_building
              AND v.qualified = 1
              AND (v.move_ref = m.ref OR v.move_ref = ''))
         THEN 1 ELSE 0 END      AS site_verified,
    (SELECT d.shift FROM verification_dispatches d
      WHERE d.loop_ref = l.ref
      ORDER BY d.move_day DESC, d.created_at DESC, d.rowid DESC LIMIT 1)
                                AS dispatch_shift,
    (SELECT d.shift_code FROM verification_dispatches d
      WHERE d.loop_ref = l.ref
      ORDER BY d.move_day DESC, d.created_at DESC, d.rowid DESC LIMIT 1)
                                AS dispatch_shift_code
FROM loops_current AS l
JOIN rooms_current AS r ON r.ref = l.rooms_ref
LEFT JOIN room_moves AS m ON m.ref = (
    SELECT mm.ref FROM room_moves mm
    WHERE mm.room_ref = l.rooms_ref
    ORDER BY mm.move_day DESC, mm.rowid DESC LIMIT 1)
WHERE l.withdrawn = 0 AND r.withdrawn = 0
ORDER BY l.ref
"""


def _build_rows(conn):
    key = database_key(conn)
    version = _VERSIONS.get(key, 0)
    cached = _CACHE.get(key)
    if cached is not None and cached[0] == version:
        return cached[1]
    try:
        raw = conn.execute(_ROSTER_SQL).fetchall()
    except sqlite3.OperationalError as error:
        # 新库尚未应用 060 迁移时（极旧的外部库）退化为不带迁址信息的名单。
        if "room_moves" not in str(error):
            raise
        raw = conn.execute("""
            SELECT l.ref AS loop_ref, l.revision AS loop_revision,
                   l.withdrawn AS loop_withdrawn,
                   l.source AS loop_source, l.recorded_at AS loop_recorded_at,
                   l.room_key AS room_key, l.rooms_ref AS room_ref,
                   l.rooms_revision AS rooms_revision,
                   l.protocol AS protocol, l.signal AS signal,
                   l.rank AS loop_rank, l.score AS loop_score,
                   r.revision AS room_revision, r.withdrawn AS room_withdrawn,
                   r.building AS registered_building, r.seats AS seats,
                   CAST(NULL AS TEXT) AS move_ref,
                   CAST(NULL AS TEXT) AS from_building,
                   CAST(NULL AS TEXT) AS moved_building,
                   CAST(NULL AS TEXT) AS move_day,
                   CAST(NULL AS TEXT) AS shift_start,
                   CAST(NULL AS TEXT) AS move_status,
                   0 AS site_verified,
                   CAST(NULL AS TEXT) AS dispatch_shift,
                   CAST(NULL AS TEXT) AS dispatch_shift_code
            FROM loops_current l
            JOIN rooms_current r ON r.ref = l.rooms_ref
            WHERE l.withdrawn=0 AND r.withdrawn=0
            ORDER BY l.ref
        """).fetchall()
    rows = []
    for item in raw:
        d = dict(item)
        moved = bool(d.get("move_ref"))
        verified = bool(d.get("site_verified"))
        pending = moved and not verified
        effective_building = d.get("moved_building") or d["registered_building"]
        in_use = not pending
        entry = {
            # 环路号与既有 loop 记录保持同一套字段名。
            "ref": d["loop_ref"],
            "loop_ref": d["loop_ref"],
            "loop": d["loop_ref"],
            "loop_key": d["loop_ref"],
            "revision": d["loop_revision"],
            "loop_revision": d["loop_revision"],
            "withdrawn": d["loop_withdrawn"],
            "source": d["loop_source"],
            "recorded_at": d["loop_recorded_at"],
            "protocol": d["protocol"],
            "signal": d["signal"],
            "rank": d["loop_rank"],
            "score": d["loop_score"],
            # 所属呼叫间。
            "room_ref": d["room_ref"],
            "rooms_ref": d["room_ref"],
            "room": d["room_ref"],
            "room_key": d["room_key"] or d["room_ref"],
            "rooms_revision": d["rooms_revision"],
            "room_revision": d["room_revision"],
            "building": effective_building,
            "registered_building": d["registered_building"],
            "seats": d["seats"],
            # 迁址与新址核验状态。
            "moved": moved,
            "move_ref": d.get("move_ref"),
            "from_building": d.get("from_building"),
            "moved_building": d.get("moved_building"),
            "move_day": d.get("move_day"),
            "shift_start": d.get("shift_start"),
            "move_status": d.get("move_status"),
            "site_verified": verified,
            "new_site_verified": verified,
            "pending_new_site": pending,
            "in_use": in_use,
            "status": "in_use" if in_use else "awaiting_new_site_verification",
            "roster_status": "in_use" if in_use else "pending_verification",
            "dispatch_shift": d.get("dispatch_shift"),
            "dispatch_shift_code": d.get("dispatch_shift_code"),
        }
        rows.append(entry)
    _CACHE[key] = (version, tuple(rows))
    return tuple(rows)


def _filters(body):
    building = body.get("building") or body.get("site") or body.get("location")
    room = body.get("room") or body.get("room_ref") or body.get("room_key")
    loop = body.get("loop") or body.get("loop_ref") or body.get("loop_key") \
        or body.get("loop_number")
    scope = str(body.get("scope") or body.get("view") or "all").strip().lower()
    if body.get("only_in_use") is True or body.get("in_use_only") is True:
        scope = "in_use"
    if body.get("include_pending") is False:
        scope = "in_use"
    try:
        limit = int(body.get("limit", 0) or 0)
    except (TypeError, ValueError):
        raise BusinessError("limit expects an integer", 400,
                            code="invalid_field") from None
    return building, room, loop, scope, max(0, limit)


def _select(rows, body):
    building, room, loop, scope, limit = _filters(body)
    selected = list(rows)
    if building:
        selected = [e for e in selected
                    if e["building"] == building
                    or e["registered_building"] == building
                    or e.get("moved_building") == building]
    if room:
        selected = [e for e in selected if e["room_ref"] == room]
    if loop:
        selected = [e for e in selected if e["loop_ref"] == loop]
    if scope in ("in_use", "active", "eligible", "verified"):
        selected = [e for e in selected if e["in_use"]]
    elif scope in ("pending", "awaiting"):
        selected = [e for e in selected if e["pending_new_site"]]
    if limit:
        selected = selected[:limit]
    return selected, scope


def _envelope(rows, selected, scope):
    in_use = [e for e in rows if e["in_use"]]
    pending = [e for e in rows if e["pending_new_site"]]
    return {
        # 主名单：默认返回整份在册环路（含迁址待验标记），保证“整份名单”可计数。
        "entries": selected,
        "roster": selected,
        "loops": selected,
        "items": selected,
        "records": selected,
        # 策略视图：只有新址已核验（或未迁址）的环路才真正“在用”。
        "in_use_entries": in_use,
        "active_entries": in_use,
        "pending_entries": pending,
        "pending": pending,
        "scope": scope,
        "after": None,
        "total": len(rows),
        "count": len(selected),
        "in_use_count": len(in_use),
        "pending_count": len(pending),
    }


def roster(conn, body, role):
    """点名：返回全楼整份在用环路名单（单查询 + 缓存）。"""
    rows = _build_rows(conn)
    selected, scope = _select(rows, body or {})
    return _envelope(rows, selected, scope)


# 命令别名。
list_roster = roster
roll_call = roster
rollcall = roster
list_in_use = roster
in_use_roster = roster
roster_list = roster
list_in_use_roster = roster
get_roster = roster
fetch_roster = roster
snapshot_roster = roster
roll_call_roster = roster
list_all_roster = roster


def active_roster(conn, body, role):
    """严格在用名册：排除已迁址但新址尚未核验的房间环路。"""
    merged = dict(body or {})
    merged["scope"] = "in_use"
    return roster(conn, merged, role)


in_use_only = active_roster
active_list = active_roster
eligible_roster = active_roster
list_active_loops = active_roster
