# 环听 · 呼叫间感应环路选房

共享呼叫间感应环路测量 → 含协议版本和测量可信度的无障碍选房结果

## 工作台命令

| 操作 | HTTP / CLI 命令 | 主输入 | 结果字段 |
|---|---|---|---|
| 呼叫间 | `room` | building, seats | rank, score |
| 感应环路 | `loop` | room_key, protocol, signal | rank, score |
| 测量样本 | `sample` | loop_key, unit, value | rank, score |
| 特征契约 | `contract` | version, unit, sample_key | rank, score |
| 无障碍选房 | `recommendation` | contract_key, room_key, fallback | rank, score |

首次启动需要 Python 3.11.2，无需安装依赖。数据库默认写到 `data/service.sqlite3`。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app commands --role operator
python3 -m app call inspect-recommendation --body '{"ref": "rec-4"}' 
python3 -m unittest
pytest -q
docker compose up -d --build --wait
```

HTTP 的 `POST /session` 接收 `role` 与 `password`，业务指令由 `POST /commands/<命令>` 执行。观测、操作、管理角色的本地开发密码依次为 `viewer-demo`、`operator-demo`、`admin-demo`。

每个业务命令都有 `inspect-`、`history-`、`withdraw-` 和 `list-` 对应入口。首次登记使用 0 版；更新携带 `expected_revision`。查询会逐层核对发布或撤回记录。只有管理角色可撤回记录，历史读取限于操作和管理角色。

运行说明见 [HTTP 命令](docs/http.md)、[持久化](docs/persistence.md)、[业务操作](docs/workflow.md)。采用 MIT 许可证。


## 在线接口

按环路测量、房间人数、单位和采样时间检索。兼容状态决定结果进入可确认名单或仅供人工核验，兜底携带失败原因。

```sh
python3 -m app call find-hearing-rooms --body '{"building": "南塔", "people": 4, "feature_version": 2}'
```

确认数据的在线传播时，查询 `inspect-recommendation` 可读取持久化回执。

## 迁址核验派工（wangxu-0125）

座位数修改不再隐藏原地环路；`roster` 提供 64 环路级别的毫秒级整份在用名册；
`move-room` / `verify-room` / `plan-verification` / `dispatch-verification` /
`inspect-dispatch` / `room-status` 覆盖东楼迁址、按班次容量派工、新址核验门控
与回执幂等重试。完整叙事回放与自检：

```sh
python3 -m app scenario
python3 -m pytest tests/test_wangxu_0125.py -q
```

详见 [东楼迁址 · 新址核验 · 按环路号派工](docs/migration-dispatch.md)。
