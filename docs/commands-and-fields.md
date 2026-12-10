# 请求字段和参照关系

- `room` 读取 building, seats，关联 无外部记录。示例请求 `{"ref": "room-4", "building": "南塔", "seats": 8}`。
- `loop` 读取 room_key, protocol, signal，关联 rooms。示例请求 `{"ref": "loop-4", "room_key": "room-4", "protocol": "IEC60118", "signal": 92, "rooms": "room-4"}`。
- `sample` 读取 loop_key, unit, value，关联 loops。示例请求 `{"ref": "sample-4", "loop_key": "loop-4", "unit": "dB", "value": 82, "loops": "loop-4"}`。
- `contract` 读取 version, unit, sample_key，关联 samples。示例请求 `{"ref": "contract-v2", "version": 2, "unit": "dB", "sample_key": "sample-4", "samples": "sample-4"}`。
- `recommendation` 读取 contract_key, room_key, fallback，关联 contracts, rooms。示例请求 `{"ref": "rec-4", "contract_key": "contract-v2", "room_key": "room-4", "fallback": false, "contracts": "contract-v2", "rooms": "room-4"}`。
