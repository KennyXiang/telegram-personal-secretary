-- skill: fitness
CREATE TABLE fitness_plan (
    weekday INTEGER PRIMARY KEY,     -- 1=周一 … 7=周日; no row = rest day
    name TEXT NOT NULL,              -- e.g. 上肢A
    exercises TEXT NOT NULL,         -- one exercise per line, e.g. "器械平推胸 3×8–12"
    updated_at TEXT NOT NULL
);

CREATE TABLE workouts (
    day TEXT PRIMARY KEY,            -- YYYY-MM-DD in owner's zone; logging again overwrites
    plan_name TEXT,
    status TEXT NOT NULL,            -- done | partial | skipped
    note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE body_metrics (
    day TEXT PRIMARY KEY,            -- YYYY-MM-DD in owner's zone
    weight REAL,                     -- kg, morning
    waist REAL,                      -- cm
    created_at TEXT NOT NULL
);
