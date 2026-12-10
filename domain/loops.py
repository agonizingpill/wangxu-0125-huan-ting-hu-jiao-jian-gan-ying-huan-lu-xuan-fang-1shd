"""感应环路 · 环听 · 呼叫间感应环路选房。"""
from math import exp, isfinite, log1p
from hashlib import blake2b
import re
import unicodedata

from domain.contract import require_bool, require_text, require_int
from domain import rooms as rooms_module
from runtime.errors import BusinessError


def derive(conn, room_key, protocol, signal, rooms):
    if protocol != "IEC60118" or signal < 60:
        raise BusinessError("Room loop does not meet the hearing protocol", code="domain_rejection")
    return {"rank": 1, "score": signal}


def current(conn, reference):
    return conn.execute(
        "SELECT * FROM loops_current WHERE ref=?",
        (reference,),
    ).fetchone()


def read_live(conn, reference):
    row = current(conn, reference)
    if row is None or row["withdrawn"]:
        return None
    # 环路登记时钉住的 rooms_revision 只用于溯源；呼叫间改座位数会产生新的
    # 房间修订，但原地未动的环路仍属于同一间房。只要房间引用当前仍有效（未撤回），
    # 环路就在用名册中。房间被撤回时 current 行为 withdrawn=1，这里随之隐藏。
    room = rooms_module.current(conn, row["rooms_ref"])
    if room is None or room["withdrawn"]:
        return None
    return dict(row)


def apply(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    expect = require_int(body, "expected_revision", 0, 1000000000, default=0)
    source = require_text(body, "source", limit=80, default=role)
    old = current(conn, reference)
    observed = old["revision"] if old else 0
    if expect != observed:
        raise BusinessError("Revision changed since last inspection", code="stale_revision")
    if old and old["withdrawn"]:
        raise BusinessError("Withdrawn references are closed", code="withdrawn")
    room_key = require_text(body, 'room_key')
    protocol = require_text(body, 'protocol')
    signal = require_int(body, 'signal', 0, 100)
    rooms = rooms_module.read_live(conn, require_text(body, 'rooms', limit=80))
    if rooms is None:
        raise BusinessError("Unavailable rooms reference", code="stale_reference")
    outcome = derive(conn, room_key, protocol, signal, rooms)
    record = {
        'room_key': room_key,
        'protocol': protocol,
        'signal': signal,
        'rooms_ref': rooms["ref"],
        'rooms_revision': rooms["revision"],
        **outcome,
    }
    save(conn, reference, observed + 1, 0, source, observed or None, record)
    _invalidate_roster(conn)
    return dict(current(conn, reference))


def _invalidate_roster(conn):
    try:
        from domain import roster
        roster.invalidate(conn)
    except ImportError:
        pass


def save(conn, reference, revision, withdrawn, source, prior, record):
    conn.execute(
        "INSERT INTO loops_revisions (ref, revision, withdrawn, source, prior, room_key, protocol, signal, rank, score, rooms_ref, rooms_revision) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reference, revision, withdrawn, source, prior, *(record[k] for k in (
            'room_key',
            'protocol',
            'signal',
            'rank',
            'score',
            'rooms_ref',
            'rooms_revision',
        ))),
    )


def inspect(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    row = current(conn, reference)
    if row is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    active = read_live(conn, reference)
    if active is None and role == "viewer":
        return {"ref": reference, "revision": row["revision"], "status": "unavailable"}
    return {**dict(row), "status": "current" if active is not None else "unavailable"}


def history(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    prior_to = require_int(body, "before_revision", 1, 1000000001, default=1000000001)
    maximum = require_int(body, "limit", 1, 100, default=25)
    rows = conn.execute(
        "SELECT * FROM loops_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
        (reference, prior_to, maximum),
    ).fetchall()
    if not rows and current(conn, reference) is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    return {"ref": reference, "revisions": [dict(row) for row in rows]}


def withdraw(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    expect = require_int(body, "expected_revision", 1, 1000000000)
    reason = require_text(body, "reason", limit=80)
    old = current(conn, reference)
    if old is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    if old["revision"] != expect:
        raise BusinessError("Revision changed since last inspection", code="stale_revision")
    if old["withdrawn"]:
        return {"ref": reference, "revision": expect, "status": "withdrawn"}
    save(conn, reference, expect + 1, 1, reason, expect, old)
    _invalidate_roster(conn)
    return {"ref": reference, "revision": expect + 1, "status": "withdrawn"}


def available(conn, body, role):
    cursor = require_text(body, "after", limit=80, default="", allow_empty=True)
    maximum = require_int(body, "limit", 1, 100, default=25)
    candidates = conn.execute(
        "SELECT ref FROM loops_current WHERE ref>? AND withdrawn=0 ORDER BY ref",
        (cursor,),
    )
    entries = []
    for candidate in candidates:
        row = read_live(conn, candidate["ref"])
        if row is not None:
            entries.append(row)
            if len(entries) >= maximum:
                break
    return {"entries": entries, "after": entries[-1]["ref"] if len(entries) == maximum else None}
