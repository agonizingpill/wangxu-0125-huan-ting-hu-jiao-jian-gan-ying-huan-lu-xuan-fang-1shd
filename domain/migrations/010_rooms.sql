CREATE TABLE rooms_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    building TEXT NOT NULL CHECK(length(building) BETWEEN 1 AND 400),
seats INTEGER NOT NULL CHECK (seats BETWEEN 1 AND 100),
rank INTEGER NOT NULL,
score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES rooms_revisions (ref, revision)
);
CREATE INDEX rooms_unwithdrawn_reference ON rooms_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX rooms_by_timestamp ON rooms_revisions (recorded_at, ref, revision);
CREATE VIEW rooms_current AS
    SELECT r.* FROM rooms_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM rooms_revisions AS v WHERE v.ref=r.ref
    );
