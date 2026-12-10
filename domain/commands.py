"""CLI and HTTP command table for 环听 · 呼叫间感应环路选房."""
from domain import rooms, loops, samples, contracts, recommendations

ALL = ("viewer", "operator", "admin")
TEAM = ("operator", "admin")
ADMIN = ("admin",)

OPERATIONS = {
    'room': (rooms.apply, TEAM),
    'inspect-room': (rooms.inspect, ALL),
    'history-room': (rooms.history, TEAM),
    'withdraw-room': (rooms.withdraw, ADMIN),
    'list-room': (rooms.available, ALL),
    'loop': (loops.apply, TEAM),
    'inspect-loop': (loops.inspect, ALL),
    'history-loop': (loops.history, TEAM),
    'withdraw-loop': (loops.withdraw, ADMIN),
    'list-loop': (loops.available, ALL),
    'sample': (samples.apply, TEAM),
    'inspect-sample': (samples.inspect, ALL),
    'history-sample': (samples.history, TEAM),
    'withdraw-sample': (samples.withdraw, ADMIN),
    'list-sample': (samples.available, ALL),
    'contract': (contracts.apply, TEAM),
    'inspect-contract': (contracts.inspect, ALL),
    'history-contract': (contracts.history, TEAM),
    'withdraw-contract': (contracts.withdraw, ADMIN),
    'list-contract': (contracts.available, ALL),
    'recommendation': (recommendations.apply, TEAM),
    'inspect-recommendation': (recommendations.inspect, ALL),
    'history-recommendation': (recommendations.history, TEAM),
    'withdraw-recommendation': (recommendations.withdraw, ADMIN),
    'list-recommendation': (recommendations.available, ALL),
}

# Reads and policy-sensitive outcomes observe the newest upstream versions.
NO_REPLAY = frozenset({
    'inspect-room',
    'history-room',
    'withdraw-room',
    'list-room',
    'loop',
    'inspect-loop',
    'history-loop',
    'withdraw-loop',
    'list-loop',
    'sample',
    'inspect-sample',
    'history-sample',
    'withdraw-sample',
    'list-sample',
    'contract',
    'inspect-contract',
    'history-contract',
    'withdraw-contract',
    'list-contract',
    'recommendation',
    'inspect-recommendation',
    'history-recommendation',
    'withdraw-recommendation',
    'list-recommendation',
})


from domain import hearing_features
OPERATIONS['find-hearing-rooms'] = (hearing_features.search_loops, ('viewer', 'operator', 'admin'))
NO_REPLAY = NO_REPLAY | {'find-hearing-rooms'}
