"""Install stable fixtures and replay the actual command handlers."""
import json
from pathlib import Path

from domain import rooms, loops, samples, contracts, recommendations
from runtime.errors import BusinessError

DATA = Path(__file__).resolve().parents[1] / "fixtures" / "desk.json"
MODULES = {
    'rooms': rooms,
    'loops': loops,
    'samples': samples,
    'contracts': contracts,
    'recommendations': recommendations,
}


def samples():
    return json.loads(DATA.read_text(encoding="utf-8"))


def seed(conn):
    source = samples()
    for key, module in MODULES.items():
        record = source[key]
        if module.current(conn, record["ref"]) is None:
            module.apply(conn, record, "operator")
    return {"examples": len(source), "desk": 'rec-4'}


def demo(conn):
    source = samples()
    target = source['recommendations']["ref"]
    clean = recommendations.inspect(conn, {"ref": target}, "viewer")
    changed = {**source['recommendations'], **{'fallback': True}, "ref": "correction-example"}
    dirty = recommendations.apply(conn, changed, "operator")
    reference = source['rooms']["ref"]
    stop = rooms.withdraw(conn, {"ref": reference, "expected_revision": 1, "reason": "source change"}, "admin")
    now = recommendations.inspect(conn, {"ref": target}, "viewer")
    return {"result": clean, "dirty": dirty, "source_revision": stop, "current_view": now}
