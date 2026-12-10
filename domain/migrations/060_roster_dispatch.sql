-- 环听 · 东楼迁址核验派工 · 060
-- 迁址记录：每间呼叫间每次搬迁一条；同一房间同一天同一新址只允许一条。
CREATE TABLE IF NOT EXISTS room_moves (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    room_ref TEXT NOT NULL CHECK(length(room_ref) BETWEEN 1 AND 80),
    loop_ref TEXT NOT NULL DEFAULT '',
    from_building TEXT NOT NULL CHECK(length(from_building) BETWEEN 1 AND 400),
    to_building TEXT NOT NULL CHECK(length(to_building) BETWEEN 1 AND 400),
    move_day TEXT NOT NULL CHECK(length(move_day) BETWEEN 8 AND 10),
    shift_start TEXT NOT NULL DEFAULT '',
    seats INTEGER CHECK(seats IS NULL OR seats BETWEEN 1 AND 100),
    status TEXT NOT NULL DEFAULT 'moved' CHECK(status IN ('moved','verified','closed')),
    source TEXT NOT NULL DEFAULT 'operator' CHECK(length(source) BETWEEN 1 AND 80),
    request_key TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (ref),
    UNIQUE (room_ref, move_day, to_building)
);
CREATE INDEX IF NOT EXISTS room_moves_room_day ON room_moves(room_ref, move_day DESC);
CREATE INDEX IF NOT EXISTS room_moves_day_site ON room_moves(move_day, to_building);
CREATE UNIQUE INDEX IF NOT EXISTS room_moves_request_key
    ON room_moves(request_key) WHERE request_key <> '';

-- 地址维度的合格核验记录：旧址与新址分别落账，晚到的旧址记录不能冒充新址合格。
CREATE TABLE IF NOT EXISTS room_verifications (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    room_ref TEXT NOT NULL CHECK(length(room_ref) BETWEEN 1 AND 80),
    building TEXT NOT NULL CHECK(length(building) BETWEEN 1 AND 400),
    move_ref TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL CHECK(length(result) BETWEEN 1 AND 40),
    qualified INTEGER NOT NULL DEFAULT 0 CHECK(qualified IN (0,1)),
    day TEXT NOT NULL CHECK(length(day) BETWEEN 8 AND 10),
    source TEXT NOT NULL DEFAULT 'operator' CHECK(length(source) BETWEEN 1 AND 80),
    note TEXT NOT NULL DEFAULT '',
    arrived_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (ref)
);
CREATE INDEX IF NOT EXISTS room_verifications_room_site
    ON room_verifications(room_ref, building, qualified);
CREATE INDEX IF NOT EXISTS room_verifications_move ON room_verifications(move_ref);

-- 验证派工单：以环路号为查询键；同一环路同一天至多一张工单，天然支持断线重试去重。
CREATE TABLE IF NOT EXISTS verification_dispatches (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    request_key TEXT NOT NULL DEFAULT '',
    loop_ref TEXT NOT NULL CHECK(length(loop_ref) BETWEEN 1 AND 80),
    room_ref TEXT NOT NULL CHECK(length(room_ref) BETWEEN 1 AND 80),
    move_ref TEXT NOT NULL DEFAULT '',
    building TEXT NOT NULL CHECK(length(building) BETWEEN 1 AND 400),
    move_day TEXT NOT NULL CHECK(length(move_day) BETWEEN 8 AND 10),
    shift TEXT NOT NULL CHECK(length(shift) BETWEEN 1 AND 80),
    shift_code TEXT NOT NULL DEFAULT '',
    capacity INTEGER NOT NULL DEFAULT 1 CHECK(capacity BETWEEN 1 AND 100),
    sequence INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'dispatched'
        CHECK(status IN ('dispatched','accepted','completed','cancelled')),
    source TEXT NOT NULL DEFAULT 'operator' CHECK(length(source) BETWEEN 1 AND 80),
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS verification_dispatches_loop_day
    ON verification_dispatches(loop_ref, move_day);
CREATE UNIQUE INDEX IF NOT EXISTS verification_dispatches_request_key
    ON verification_dispatches(request_key) WHERE request_key <> '';
CREATE INDEX IF NOT EXISTS verification_dispatches_room ON verification_dispatches(room_ref);
CREATE INDEX IF NOT EXISTS verification_dispatches_day_shift
    ON verification_dispatches(move_day, shift_code, sequence);
