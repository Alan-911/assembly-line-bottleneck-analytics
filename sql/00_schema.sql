-- Relational schema for the assembly-line dataset.
-- Plain ANSI DDL: runs unchanged on DuckDB and PostgreSQL (verified on PostgreSQL 17, see src/check_postgres.py).

CREATE TABLE stations (
    station_id          VARCHAR(4)  PRIMARY KEY,
    station_name        VARCHAR(64) NOT NULL,
    sequence_no         INTEGER     NOT NULL UNIQUE,
    target_cycle_sec    INTEGER     NOT NULL,
    is_inspection_point BOOLEAN     NOT NULL
);

CREATE TABLE suppliers (
    supplier_id           VARCHAR(8)  PRIMARY KEY,
    supplier_name         VARCHAR(64) NOT NULL,
    country               CHAR(2)     NOT NULL,
    quoted_lead_time_days INTEGER     NOT NULL
);

CREATE TABLE components (
    component_id   VARCHAR(4)  PRIMARY KEY,
    component_name VARCHAR(64) NOT NULL,
    station_id     VARCHAR(4)  NOT NULL REFERENCES stations (station_id),
    qty_per_unit   INTEGER     NOT NULL,
    supplier_id    VARCHAR(8)  NOT NULL REFERENCES suppliers (supplier_id),
    unit_cost_usd  NUMERIC(10, 2) NOT NULL,
    reorder_point  INTEGER     NOT NULL,          -- current planner setting
    order_qty      INTEGER     NOT NULL
);

CREATE TABLE defect_codes (
    defect_code         VARCHAR(8)  PRIMARY KEY,
    description         VARCHAR(64) NOT NULL,
    category            VARCHAR(32) NOT NULL,
    detected_at_station VARCHAR(4)  NOT NULL REFERENCES stations (station_id),
    linked_component_id VARCHAR(4)  REFERENCES components (component_id)
);

CREATE TABLE units (
    unit_id           VARCHAR(8)  PRIMARY KEY,
    serial_no         VARCHAR(16) NOT NULL UNIQUE,
    product_variant   VARCHAR(16) NOT NULL,
    release_ts        TIMESTAMP   NOT NULL,
    release_shift     CHAR(1)     NOT NULL,
    completed_ts      TIMESTAMP   NOT NULL,
    final_disposition VARCHAR(10) NOT NULL
);

CREATE TABLE assembly_logs (
    log_id          BIGINT      PRIMARY KEY,
    unit_id         VARCHAR(8)  NOT NULL REFERENCES units (unit_id),
    station_id      VARCHAR(4)  NOT NULL REFERENCES stations (station_id),
    shift           CHAR(1)     NOT NULL,
    queue_wait_sec  DOUBLE PRECISION NOT NULL,  -- time waiting for the station to free up
    start_ts        TIMESTAMP   NOT NULL,
    end_ts          TIMESTAMP   NOT NULL,
    cycle_time_sec  DOUBLE PRECISION NOT NULL,  -- hands-on processing time incl. retries
    downtime_sec    DOUBLE PRECISION NOT NULL,  -- station stopped while this unit was at/next in line
    downtime_reason VARCHAR(24),
    retry_flag      BOOLEAN     NOT NULL,
    operator_id     VARCHAR(12) NOT NULL,
    UNIQUE (unit_id, station_id)
);

CREATE TABLE supplier_batches (
    batch_id              VARCHAR(16) PRIMARY KEY,
    component_id          VARCHAR(4)  NOT NULL REFERENCES components (component_id),
    supplier_id           VARCHAR(8)  NOT NULL REFERENCES suppliers (supplier_id),
    qty                   INTEGER     NOT NULL,
    quoted_lead_time_days INTEGER     NOT NULL,
    actual_lead_time_days INTEGER,               -- NULL while in transit
    expedited             BOOLEAN     NOT NULL,
    quality_multiplier    DOUBLE PRECISION NOT NULL,  -- hidden ground truth; NOT used by the SQL analysis
    order_date            DATE        NOT NULL,
    received_date         DATE,
    status                VARCHAR(12) NOT NULL
);

CREATE TABLE component_inventory (
    snapshot_date    DATE       NOT NULL,
    component_id     VARCHAR(4) NOT NULL REFERENCES components (component_id),
    opening_on_hand  INTEGER    NOT NULL,
    received_qty     INTEGER    NOT NULL,
    consumed_qty     INTEGER    NOT NULL,
    closing_on_hand  INTEGER    NOT NULL,   -- negative = backorder covered by expedite
    on_order_qty     INTEGER    NOT NULL,
    order_placed_qty INTEGER    NOT NULL,
    stockout_flag    BOOLEAN    NOT NULL,
    shortage_minutes DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (snapshot_date, component_id)
);

CREATE TABLE unit_component_trace (
    unit_id      VARCHAR(8)  NOT NULL REFERENCES units (unit_id),
    component_id VARCHAR(4)  NOT NULL REFERENCES components (component_id),
    batch_id     VARCHAR(16) NOT NULL REFERENCES supplier_batches (batch_id),
    qty          INTEGER     NOT NULL,
    PRIMARY KEY (unit_id, component_id)
);

CREATE TABLE quality_inspections (
    inspection_id BIGINT      PRIMARY KEY,
    unit_id       VARCHAR(8)  NOT NULL REFERENCES units (unit_id),
    station_id    VARCHAR(4)  NOT NULL REFERENCES stations (station_id),
    attempt_no    INTEGER     NOT NULL,
    inspection_ts TIMESTAMP   NOT NULL,
    result        VARCHAR(4)  NOT NULL CHECK (result IN ('PASS', 'FAIL')),
    defect_code   VARCHAR(8)  REFERENCES defect_codes (defect_code),
    inspector_id  VARCHAR(12) NOT NULL,
    UNIQUE (unit_id, station_id, attempt_no)
);

CREATE INDEX ix_logs_station_start ON assembly_logs (station_id, start_ts);
CREATE INDEX ix_insp_unit          ON quality_inspections (unit_id, station_id);
CREATE INDEX ix_trace_batch        ON unit_component_trace (batch_id);
