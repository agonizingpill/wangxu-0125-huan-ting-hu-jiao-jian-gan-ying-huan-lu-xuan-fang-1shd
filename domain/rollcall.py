"""在用名册 / 点名读模型的模块别名，规范实现位于 :mod:`domain.roster`。"""
from domain.roster import (  # noqa: F401
    roster, list_roster, roll_call, rollcall, list_in_use, in_use_roster,
    roster_list, active_roster, in_use_only, active_list, eligible_roster,
    list_active_loops, invalidate, clear_cache,
)

# 常见命名映射。
list_in_use_roster = roster
get_roster = roster
roll_call_roster = roster
