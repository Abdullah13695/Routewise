-- RouteWise AI: the same database design written for MySQL 8.
-- The running app uses SQLite (zero setup). This file is provided because the
-- project proposal names MySQL; the tables, keys and relations are identical.

CREATE DATABASE IF NOT EXISTS routewise CHARACTER SET utf8mb4;
USE routewise;

CREATE TABLE users (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    full_name     VARCHAR(120) NOT NULL,
    email         VARCHAR(190) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE vehicles (
    id                   INT AUTO_INCREMENT PRIMARY KEY,
    user_id              INT NOT NULL,
    name                 VARCHAR(80) NOT NULL DEFAULT 'My car',
    fuel_efficiency_kmpl DECIMAL(6,2) NOT NULL CHECK (fuel_efficiency_kmpl > 0),
    fuel_price_per_litre DECIMAL(8,2) NOT NULL CHECK (fuel_price_per_litre >= 0),
    is_default           TINYINT(1) NOT NULL DEFAULT 1,
    created_at           DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE locations (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    user_id    INT NOT NULL,
    label      VARCHAR(120) NOT NULL,
    address    VARCHAR(255) NOT NULL DEFAULT '',
    latitude   DOUBLE NOT NULL,
    longitude  DOUBLE NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE routes (
    id                    INT AUTO_INCREMENT PRIMARY KEY,
    user_id               INT NOT NULL,
    title                 VARCHAR(150) NOT NULL,
    start_label           VARCHAR(190) NOT NULL,
    start_address         VARCHAR(255) NOT NULL DEFAULT '',
    start_lat             DOUBLE NOT NULL,
    start_lon             DOUBLE NOT NULL,
    return_to_start       TINYINT(1) NOT NULL DEFAULT 0,
    objective             ENUM('distance','time') NOT NULL DEFAULT 'distance',
    total_distance_km     DECIMAL(10,2) NOT NULL,
    total_duration_min    DECIMAL(10,1) NOT NULL,
    original_distance_km  DECIMAL(10,2),
    original_duration_min DECIMAL(10,1),
    fuel_efficiency_kmpl  DECIMAL(6,2) NOT NULL,
    fuel_price_per_litre  DECIMAL(8,2) NOT NULL,
    fuel_litres           DECIMAL(10,2) NOT NULL,
    fuel_cost             DECIMAL(12,2) NOT NULL,
    data_source           VARCHAR(80) NOT NULL DEFAULT 'OSRM road data',
    created_at            DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE route_stops (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    route_id    INT NOT NULL,
    sequence_no INT NOT NULL,
    original_no INT,
    label       VARCHAR(190) NOT NULL,
    address     VARCHAR(255) NOT NULL DEFAULT '',
    latitude    DOUBLE NOT NULL,
    longitude   DOUBLE NOT NULL,
    is_fixed    TINYINT(1) NOT NULL DEFAULT 0,
    UNIQUE KEY uq_route_seq (route_id, sequence_no),
    FOREIGN KEY (route_id) REFERENCES routes(id) ON DELETE CASCADE
);

CREATE TABLE journey_history (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    route_id     INT NOT NULL UNIQUE,
    user_id      INT NOT NULL,
    status       ENUM('planned','completed') NOT NULL DEFAULT 'planned',
    notes        TEXT,
    completed_at DATETIME NULL,
    created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (route_id) REFERENCES routes(id) ON DELETE CASCADE,
    FOREIGN KEY (user_id)  REFERENCES users(id)  ON DELETE CASCADE
);

CREATE TABLE ai_recommendations (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    user_id    INT NOT NULL,
    route_id   INT NULL,
    question   TEXT NOT NULL,
    response   TEXT NOT NULL,
    provider   VARCHAR(40) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id)  REFERENCES users(id)  ON DELETE CASCADE,
    FOREIGN KEY (route_id) REFERENCES routes(id) ON DELETE SET NULL
);
