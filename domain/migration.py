"""迁址核验派工工作流的模块别名。

规范实现位于 :mod:`domain.relocation`；本模块保留任务叙事中的命名
（migration / move / verify / dispatch），便于按领域名直接导入。
"""
from domain.relocation import (  # noqa: F401
    record_move, move_room, migrate_room, relocate_room, apply_move,
    list_moves, inspect_move, latest_move, migration_state,
    record_verification, verify_room, record_qualification,
    add_verification, register_verification, certify_room,
    list_verifications, inspect_verification,
    create_dispatch, dispatch_verification, dispatch_room,
    assign_verification, create_work_order, dispatch_work,
    plan_dispatches, plan_verification, dispatch_moves, plan_dispatch,
    assign_shifts, dispatch_by_loop, dispatch_result, query_dispatch,
    find_dispatch, inspect_dispatch, lookup_dispatch, list_dispatches,
    complete_dispatch, finish_dispatch, verify_dispatch,
    room_status, migration_status, move_status, inspect_room_status,
)

# 叙事词汇的额外函数名。
dispatch = create_dispatch
plan = plan_dispatches
query_by_loop = dispatch_by_loop
