"""派工领域入口的模块别名，规范实现位于 :mod:`domain.relocation`。

注意 :mod:`runtime.dispatch` 是命令分发器；本模块是“验证派工”业务。
"""
from domain.relocation import (  # noqa: F401
    create_dispatch, dispatch_verification, dispatch_room,
    assign_verification, create_work_order, dispatch_work,
    plan_dispatches, plan_verification, dispatch_moves, plan_dispatch,
    assign_shifts, dispatch_by_loop, dispatch_result, query_dispatch,
    find_dispatch, inspect_dispatch, lookup_dispatch, list_dispatches,
    complete_dispatch, finish_dispatch, verify_dispatch,
)

dispatch = create_dispatch
create = create_dispatch
plan = plan_dispatches
query = dispatch_by_loop
by_loop = dispatch_by_loop
