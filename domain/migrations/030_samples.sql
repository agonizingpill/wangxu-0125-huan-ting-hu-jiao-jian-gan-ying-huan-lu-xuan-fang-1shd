CREATE TABLE samples_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    loop_key TEXT NOT NULL CHECK(length(loop_key) BETWEEN 1 AND 400),
unit TEXT NOT NULL CHECK(length(unit) BETWEEN 1 AND 400),
value INTEGER NOT NULL CHECK (value BETWEEN 0 AND 200),
rank INTEGER NOT NULL,
score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
loops_ref TEXT NOT NULL,
loops_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES samples_revisions (ref, revision),
FOREIGN KEY (loops_ref,loops_revision) REFERENCES loops_revisions (ref, revision)
);
CREATE INDEX samples_unwithdrawn_reference ON samples_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX samples_by_timestamp ON samples_revisions (recorded_at, ref, revision);
CREATE VIEW samples_current AS
    SELECT r.* FROM samples_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM samples_revisions AS v WHERE v.ref=r.ref
    );
