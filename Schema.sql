-- RouteWise AI database schema (SQLite dialect of SQL).
-- Created automatically the first time the app starts.
-- A MySQL version of the same design is in schema_mysql.sql.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name     TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS vehicles (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id              INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name                 TEXT NOT NULL DEFAULT 'My car',
    fuel_efficiency_kmpl REAL NOT NULL CHECK (fuel_efficiency_kmpl > 0),
    fuel_price_per_litre REAL NOT NULL CHECK (fuel_price_per_litre >= 0),
    is_default           INTEGER NOT NULL DEFAULT 1,
    created_at           TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS locations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label      TEXT NOT NULL,
    address    TEXT NOT NULL DEFAULT '',
    latitude   REAL NOT NULL CHECK (latitude  BETWEEN -90  AND 90),
    longitude  REAL NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS routes (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id               INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title                 TEXT NOT NULL,
    start_label           TEXT NOT NULL,
    start_address         TEXT NOT NULL DEFAULT '',
    start_lat             REAL NOT NULL,
    start_lon             REAL NOT NULL,
    return_to_start       INTEGER NOT NULL DEFAULT 0,
    objective             TEXT NOT NULL DEFAULT 'distance' CHECK (objective IN ('distance','time')),
    total_distance_km     REAL NOT NULL,
    total_duration_min    REAL NOT NULL,
    original_distance_km  REAL,
    original_duration_min REAL,
    fuel_efficiency_kmpl  REAL NOT NULL,
    fuel_price_per_litre  REAL NOT NULL,
    fuel_litres           REAL NOT NULL,
    fuel_cost             REAL NOT NULL,
    data_source           TEXT NOT NULL DEFAULT 'OSRM road data',
    created_at            TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS route_stops (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    route_id    INTEGER NOT NULL REFERENCES routes(id) ON DELETE CASCADE,
    sequence_no INTEGER NOT NULL,          -- final (planned) visiting order, 1..n
    original_no INTEGER,                   -- order the user first entered it
    label       TEXT NOT NULL,
    address     TEXT NOT NULL DEFAULT '',
    latitude    REAL NOT NULL,
    longitude   REAL NOT NULL,
    is_fixed    INTEGER NOT NULL DEFAULT 0,
    UNIQUE (route_id, sequence_no)
);

CREATE TABLE IF NOT EXISTS journey_history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    route_id     INTEGER NOT NULL UNIQUE REFERENCES routes(id) ON DELETE CASCADE,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status       TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','completed')),
    notes        TEXT NOT NULL DEFAULT '',
    completed_at TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS ai_recommendations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    route_id   INTEGER REFERENCES routes(id) ON DELETE SET NULL,
    question   TEXT NOT NULL,
    response   TEXT NOT NULL,
    provider   TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_vehicles_user  ON vehicles(user_id);
CREATE INDEX IF NOT EXISTS idx_locations_user ON locations(user_id);
CREATE INDEX IF NOT EXISTS idx_routes_user    ON routes(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_stops_route    ON route_stops(route_id, sequence_no);
CREATE INDEX IF NOT EXISTS idx_history_user   ON journey_history(user_id, status);
CREATE INDEX IF NOT EXISTS idx_ai_user        ON ai_recommendations(user_id, created_at);
