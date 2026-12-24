-- One SQL simulation of a day, without schedulers or network calls.
CREATE TABLE IF NOT EXISTS synthetic_polls(
 slot INTEGER PRIMARY KEY CHECK(slot BETWEEN 0 AND 47),
 samples TEXT NOT NULL CHECK(json_valid(samples))
);
WITH RECURSIVE slots(s) AS (SELECT 0 UNION ALL SELECT s+1 FROM slots WHERE s<47)
INSERT OR IGNORE INTO synthetic_polls
SELECT s,(WITH RECURSIVE seq(i) AS (
 SELECT s*3668/48 UNION ALL SELECT i+1 FROM seq WHERE i+1<(s+1)*3668/48)
 SELECT json_group_array(json_array(i*86400/3668,i%6,(i*137+43)%150,(i*97+1)%100)) FROM seq)
FROM slots;
