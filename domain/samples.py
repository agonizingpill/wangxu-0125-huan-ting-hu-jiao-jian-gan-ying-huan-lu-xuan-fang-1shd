"""测量样本 · 环听 · 呼叫间感应环路选房。"""
from math import log10

from domain.contract import require_bool, require_text, require_int
from domain import loops as loops_module
from runtime.errors import BusinessError


def derive(conn, loop_key, unit, value, loops):
    if loop_key != loops["ref"]:
        raise BusinessError("Measurement names a different loop", code="domain_rejection")
    normalized = unit.casefold()
    if normalized == "db" and 40 <= value <= 120:
        level = float(value)
    elif normalized == "mv" and 1 <= value <= 200:
        level = 20.0 * log10(value) + 40.0
    else:
        raise BusinessError("Measurement unit or range is incompatible", code="domain_rejection")
    return {"rank": 1, "score": max(0, min(100, round(100 - abs(level - 80))))}


def current(conn, reference):
    return conn.execute(
        "SELECT * FROM samples_current WHERE ref=?",
        (reference,),
    ).fetchone()


def read_live(conn, reference):
    row = current(conn, reference)
    if row is None or row["withdrawn"]:
        return None
    loops = loops_module.read_live(conn, row["loops_ref"])
    if loops is None or loops["revision"] != row["loops_revision"]:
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
    loop_key = require_text(body, 'loop_key')
    unit = require_text(body, 'unit')
    value = require_int(body, 'value', 0, 200)
    loops = loops_module.read_live(conn, require_text(body, 'loops', limit=80))
    if loops is None:
        raise BusinessError("Unavailable loops reference", code="stale_reference")
    outcome = derive(conn, loop_key, unit, value, loops)
    record = {
        'loop_key': loop_key,
        'unit': unit,
        'value': value,
        'loops_ref': loops["ref"],
        'loops_revision': loops["revision"],
        **outcome,
    }
    save(conn, reference, observed + 1, 0, source, observed or None, record)
    return dict(current(conn, reference))


def save(conn, reference, revision, withdrawn, source, prior, record):
    conn.execute(
        "INSERT INTO samples_revisions (ref, revision, withdrawn, source, prior, loop_key, unit, value, rank, score, loops_ref, loops_revision) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reference, revision, withdrawn, source, prior, *(record[k] for k in (
            'loop_key',
            'unit',
            'value',
            'rank',
            'score',
            'loops_ref',
            'loops_revision',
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
        "SELECT * FROM samples_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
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
    return {"ref": reference, "revision": expect + 1, "status": "withdrawn"}


def available(conn, body, role):
    cursor = require_text(body, "after", limit=80, default="", allow_empty=True)
    maximum = require_int(body, "limit", 1, 100, default=25)
    candidates = conn.execute(
        "SELECT ref FROM samples_current WHERE ref>? AND withdrawn=0 ORDER BY ref",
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
