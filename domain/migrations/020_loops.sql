CREATE TABLE loops_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    room_key TEXT NOT NULL CHECK(length(room_key) BETWEEN 1 AND 400),
protocol TEXT NOT NULL CHECK(length(protocol) BETWEEN 1 AND 400),
signal INTEGER NOT NULL CHECK (signal BETWEEN 0 AND 100),
rank INTEGER NOT NULL,
score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
rooms_ref TEXT NOT NULL,
rooms_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES loops_revisions (ref, revision),
FOREIGN KEY (rooms_ref,rooms_revision) REFERENCES rooms_revisions (ref, revision)
);
CREATE INDEX loops_unwithdrawn_reference ON loops_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX loops_by_timestamp ON loops_revisions (recorded_at, ref, revision);
CREATE VIEW loops_current AS
    SELECT r.* FROM loops_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM loops_revisions AS v WHERE v.ref=r.ref
    );
