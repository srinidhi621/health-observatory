CREATE TABLE IF NOT EXISTS blocks(
 day TEXT NOT NULL, kind TEXT NOT NULL, n INTEGER NOT NULL,
 payload TEXT NOT NULL CHECK(json_valid(payload) AND json_array_length(payload)=n),
 origin TEXT NOT NULL DEFAULT 'synthetic-v1' CHECK(origin='synthetic-v1'),
 PRIMARY KEY(day,kind)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS notes(
 client TEXT PRIMARY KEY CHECK(client IN ('chatgpt','dot')),
 exercise TEXT NOT NULL, sets INTEGER NOT NULL, reps INTEGER NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL DEFAULT 'pending',
 receipt TEXT NOT NULL DEFAULT (lower(hex(randomblob(8)))),
 CHECK((client='chatgpt' AND exercise='Cable row' AND sets=2 AND reps=8)
 OR (client='dot' AND exercise='Dumbbell press' AND sets=3 AND reps=6))
) WITHOUT ROWID;
