-- Bind the first day index (inclusive) and last day index (exclusive).
WITH RECURSIVE days(d) AS (SELECT CAST(?1 AS INTEGER) UNION ALL SELECT d+1 FROM days WHERE d+1<?2),
totals(k,t) AS (VALUES ('sample',814181),('daily',4647),('marker',49002),('activity',127),('stage',3466),('sleep',222)),
counts AS (SELECT d,k,((d+1)*t/222)-(d*t/222) AS n FROM days CROSS JOIN totals)
INSERT INTO blocks(day,kind,n,payload)
SELECT date('2030-01-01','+'||d||' days'),k,n,
(WITH RECURSIVE seq(i) AS (SELECT 0 UNION ALL SELECT i+1 FROM seq WHERE i+1<n)
 SELECT json_group_array(json_array(i*86400/n, i%6,
 CASE k WHEN 'sleep' THEN 24000+d*31 WHEN 'activity' THEN 1800+d ELSE (i*137+d*43)%150 END,
 (i*97+d)%100)) FROM seq)
FROM counts WHERE n>0 ON CONFLICT(day,kind) DO NOTHING;
