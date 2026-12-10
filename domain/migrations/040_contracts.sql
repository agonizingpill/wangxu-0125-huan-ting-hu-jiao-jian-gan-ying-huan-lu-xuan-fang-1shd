CREATE TABLE contracts_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    version INTEGER NOT NULL CHECK (version BETWEEN 1 AND 100),
unit TEXT NOT NULL CHECK(length(unit) BETWEEN 1 AND 400),
sample_key TEXT NOT NULL CHECK(length(sample_key) BETWEEN 1 AND 400),
rank INTEGER NOT NULL,
score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
samples_ref TEXT NOT NULL,
samples_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES contracts_revisions (ref, revision),
FOREIGN KEY (samples_ref,samples_revision) REFERENCES samples_revisions (ref, revision)
);
CREATE INDEX contracts_unwithdrawn_reference ON contracts_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX contracts_by_timestamp ON contracts_revisions (recorded_at, ref, revision);
CREATE VIEW contracts_current AS
    SELECT r.* FROM contracts_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM contracts_revisions AS v WHERE v.ref=r.ref
    );
