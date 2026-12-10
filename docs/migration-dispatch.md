# 东楼迁址 · 新址核验 · 按环路号派工

任务 `wangxu-0125` 的业务延展。全部为标准库实现，状态落在同一个 SQLite 库，
沿用既有命令表、角色（`viewer` / `operator` / `admin`）与幂等回执机制。

一键回放三段叙事并自检：

```sh
python3 -m app scenario
```

## 1. 改座位数不影响原地环路

呼叫间登记 `room` 每次更新（含只改 `seats`）都会追加一版 `rooms_revisions`。
环路登记 `loop` 只把当时的 `rooms_revision` 留作溯源；环路是否存活只看其
`rooms_ref` 指向的呼叫间引用当前是否有效（未撤回）。因此同一间房座位数来回
修改八次，原环路始终出现在 `list-loop` 与 `roster` 名单中。呼叫间被
`withdraw-room` 撤回时，其环路照常隐藏。

## 2. 迁址、核验与派工

### 数据模型（迁移 `060_roster_dispatch.sql`）

- `room_moves`：每次迁址一条（`ref`, `room_ref`, `loop_ref`,
  `from_building`, `to_building`, `move_day`, `shift_start`, `seats`, …）；
  同一房间同一天同一新址唯一。
- `room_verifications`：按**地址**落账的合格记录（`room_ref`, `building`,
  `move_ref`, `result`, `qualified`, `day`）。旧址与新址是不同地址，
  晚到的旧址合格记录不会满足新址门控。
- `verification_dispatches`：验证派工单，以环路号为查询键；
  `(loop_ref, move_day)` 与非空 `request_key` 各有唯一索引。

### 命令

| 操作 | 命令（含别名） | 关键输入 | 结果要点 |
|---|---|---|---|
| 迁址登记 | `move-room` / `migrate-room` / `relocate-room` / `move` | `room`, `from_building`, `to_building`（或 `building`）, `day`, `shift_start`, `seats`, `loop` | 迁址单；重复提交返回原单 `replayed=true` |
| 登记核验 | `verify-room` / `record-verification` / `verification` / `record-qualification` | `room`, `building`, `result`（`qualified`/`合格`/`passed` 等）, `day` | 地址维度合格记录；新址合格会推进迁址状态 |
| 派工 | `dispatch-verification` / `dispatch` / `create-dispatch` / `assign-verification` | `loop`（环路号）, `room` 可省略, `day`, `shift`（`本班`/`下一班`/`current`/`next`）, `request_key` | 工单；同键或同环路同日重试返回原单，不重复派工 |
| 班前分班 | `plan-verification` / `plan-dispatch` / `dispatch-moves` | `building`, `day`, `capacity`（默认 1）, `current_shift`（默认`本班`）, `next_shift`（默认`下一班`） | 按 `shift_start` 升序（早开班优先，其次座位少）分配；前 `capacity` 间归本班，其余归下一班；返回 `current` / `next` |
| 按环路号查派工 | `inspect-dispatch` / `dispatch-by-loop` / `dispatch-result` / `query-dispatch` | `loop` | 工单 + `room`、`seats`、`shift`、`building`、`room_in_use`、`migration_state` |
| 完工核验 | `complete-dispatch` / `verify-dispatch` | `loop` 或 `ref`, `result` | 工单置 `completed`，可同时登记新址合格记录 |
| 房间在用状态 | `room-status` / `migration-status` | `room` 或 `loop` | `state`: `stable` / `awaiting_new_site_verification` / `verified_at_new_site`；`in_use` 布尔 |
| 列表 | `list-moves` / `list-verifications` / `list-dispatches` | `day`、`building`、`limit` | `entries` |

CLI 重试请复用同一个 `--request-key`；HTTP 使用 `Idempotency-Key` 头。
派工类命令未加入 `NO_REPLAY`，分发层的 `service_replies` 回执重放与领域层
自然键/请求键去重共同保证“断线重试不重复派工”。

### 在用门控

房间存在迁址单且最新迁址的新址没有合格核验时，其环路标记为
`pending_new_site=true, in_use=false`；只有该新址（可关联到对应迁址单）的
合格记录能解除门控。旧址合格记录（无论多晚到达）不计入。

## 3. 在用名册性能

`roster`（别名 `list-roster`、`roll-call`、`list-in-use`）返回全楼整份
环路名单：一条 `loops_current JOIN rooms_current LEFT JOIN room_moves`
连接查询完成存活、迁址与核验标记，结果按数据库文件做进程内版本缓存，任何
名册相关写入都会失效缓存。响应同时给出：

- `entries` / `loops` / `roster`：整份名单（每条带 `in_use`、
  `pending_new_site`、`site_verified`、`building`、`seats`、
  `dispatch_shift` 等字段）；
- `in_use_entries`：应用迁址新址门控后的真正在用名单；
- `pending_entries`：待新址核验的环路；
- `total` / `in_use_count` / `pending_count`。

严格门控名单另见 `in-use-roster` / `active-roster`（等价于
`roster` 带 `{"scope": "in_use"}`）。64 条环路下连续 40 次调用，
实测 40/40 低于 8ms（缓存命中约 0.004ms，冷构建 < 1ms）。

## 4. 自测

```sh
python3 -m pytest -q                 # 含 tests/test_wangxu_0125.py 的 7 个叙事用例
python3 -m unittest discover         # 标准库 runner 同样全绿
python3 -m app scenario               # 23 项叙事自检 + 性能预算报告
```
