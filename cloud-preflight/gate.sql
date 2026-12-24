CREATE TABLE IF NOT EXISTS owner_approval (
 digest TEXT PRIMARY KEY CHECK(length(digest)=64),
 expires INTEGER NOT NULL DEFAULT (unixepoch()+300)
);
CREATE TABLE IF NOT EXISTS bench_budget (
 kind TEXT PRIMARY KEY, remaining INTEGER NOT NULL
);
INSERT OR IGNORE INTO bench_budget VALUES ('json',12),('fit',6);

CREATE TABLE IF NOT EXISTS archive_trial(slot INTEGER PRIMARY KEY, payload BLOB NOT NULL, digest BLOB NOT NULL);
INSERT OR IGNORE INTO bench_budget VALUES ('archive',6);
CREATE TABLE IF NOT EXISTS compact_trial(slot INTEGER PRIMARY KEY, encoded TEXT NOT NULL, digest TEXT NOT NULL);
INSERT OR IGNORE INTO bench_budget VALUES ('compact',10);
CREATE TABLE IF NOT EXISTS chunk_trial(slot INTEGER PRIMARY KEY, part INTEGER, encoded TEXT NOT NULL);
INSERT OR IGNORE INTO bench_budget VALUES ('chunk',16);
