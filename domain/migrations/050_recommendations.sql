CREATE TABLE recommendations_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    contract_key TEXT NOT NULL CHECK(length(contract_key) BETWEEN 1 AND 400),
room_key TEXT NOT NULL CHECK(length(room_key) BETWEEN 1 AND 400),
fallback INTEGER NOT NULL CHECK (fallback IN (0,1)),
rank INTEGER NOT NULL,
score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
contracts_ref TEXT NOT NULL,
contracts_revision INTEGER NOT NULL,
rooms_ref TEXT NOT NULL,
rooms_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES recommendations_revisions (ref, revision),
FOREIGN KEY (contracts_ref,contracts_revision) REFERENCES contracts_revisions (ref, revision),
FOREIGN KEY (rooms_ref,rooms_revision) REFERENCES rooms_revisions (ref, revision)
);
CREATE INDEX recommendations_unwithdrawn_reference ON recommendations_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX recommendations_by_timestamp ON recommendations_revisions (recorded_at, ref, revision);
CREATE VIEW recommendations_current AS
    SELECT r.* FROM recommendations_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM recommendations_revisions AS v WHERE v.ref=r.ref
    );
