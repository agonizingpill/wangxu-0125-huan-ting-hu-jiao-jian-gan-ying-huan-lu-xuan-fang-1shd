# 业务操作路径

共享呼叫间感应环路测量 → 含协议版本和测量可信度的无障碍选房结果

| 接续来源 | 操作 | 可核验结果 |
|---|---|---|
| 上游登记 | `room` | `{"rank": 1, "score": 89}` |
| rooms | `loop` | `{"rank": 1, "score": 92}` |
| loops | `sample` | `{"rank": 1, "score": 98}` |
| samples | `contract` | `{"rank": 1, "score": 98}` |
| contracts、rooms | `recommendation` | `{"rank": 1, "score": 95}` |

先执行 `python3 -m app demo`。示例会在临时数据库内重放当前结果、传入脏输入、撤回源记录、重新读取下游结果。`fixtures/desk.json` 可作为真实输入格式示例。

## 毫伏采样升级

`sample` 支持 dB 和 mV。毫伏输入须绑定真实环路，再使用 `contract` 登记版本 3 或更新的契约，将表示转换为 dB。使用版本 2 的客户端遇到这类读数会收到人工核验结果。
