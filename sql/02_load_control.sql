-- Load monitoring and reconciliation. The ETL writes these tables; nothing
-- here reads the clean baseline or the corruption manifest.

CREATE TABLE warehouse.load_batch (
    batch_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- SHA-256 over the names and SHA-256 hashes of all input files.
    input_sha256  char(64) NOT NULL,
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,
    status        text NOT NULL DEFAULT 'running'
                  CHECK (status IN ('running', 'succeeded', 'failed')),
    error_message text,
    CHECK ((status = 'running') = (finished_at IS NULL)),
    CHECK ((status = 'failed') = (error_message IS NOT NULL)),
    CHECK (finished_at >= started_at)
);

-- One row per source file read in a batch, written with the final counts in
-- the same transaction as the warehouse rows.
CREATE TABLE warehouse.load_file (
    batch_id               bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file            text NOT NULL,
    file_sha256            char(64) NOT NULL,
    rows_received          integer NOT NULL DEFAULT 0 CHECK (rows_received >= 0),
    rows_accepted          integer NOT NULL DEFAULT 0 CHECK (rows_accepted >= 0),
    rows_rejected          integer NOT NULL DEFAULT 0 CHECK (rows_rejected >= 0),
    rows_duplicate         integer NOT NULL DEFAULT 0 CHECK (rows_duplicate >= 0),
    -- Accepted rows loaded against an unknown (-1) dimension member.
    rows_unknown_reference integer NOT NULL DEFAULT 0 CHECK (rows_unknown_reference >= 0),
    PRIMARY KEY (batch_id, source_file),
    -- Every source row has exactly one disposition.
    CHECK (rows_received = rows_accepted + rows_rejected + rows_duplicate),
    CHECK (rows_unknown_reference <= rows_accepted)
);

-- Disposition of each source row that had at least one validation issue.
-- Rows without issues are accepted and not listed. One row per source row,
-- so a row with several issues is still counted once.
CREATE TABLE warehouse.load_row (
    batch_id          bigint NOT NULL,
    source_file       text NOT NULL,
    source_row_number integer NOT NULL CHECK (source_row_number > 0),
    disposition       text NOT NULL CHECK (disposition IN ('accepted', 'rejected', 'duplicate')),
    PRIMARY KEY (batch_id, source_file, source_row_number),
    FOREIGN KEY (batch_id, source_file) REFERENCES warehouse.load_file
);

CREATE TABLE warehouse.validation_issue (
    issue_id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id          bigint NOT NULL,
    source_file       text NOT NULL,
    source_row_number integer NOT NULL,
    rule_code         text NOT NULL,   -- e.g. missing_value, unknown_customer, net_mismatch
    column_name       text,            -- NULL for rules on the whole row
    raw_value         text,
    is_blocking       boolean NOT NULL, -- true when the issue rejects the row
    FOREIGN KEY (batch_id, source_file, source_row_number) REFERENCES warehouse.load_row
);
-- Issues are read per source row; the primary key does not cover that.
CREATE INDEX validation_issue_row_idx
    ON warehouse.validation_issue (batch_id, source_file, source_row_number);

-- Sales reconciliation per batch, month and document type. control_* come
-- from the source system's control file; every other figure is computed by
-- the ETL from the extract or the warehouse. Sums include only parseable
-- values: lines whose amount or quantity cannot be read are counted in the
-- *_unparsed_* columns and never treated as zero. Quantities and amounts are
-- signed (credit notes negative).
CREATE TABLE warehouse.sales_reconciliation (
    batch_id                  bigint NOT NULL REFERENCES warehouse.load_batch,
    period_month              date CHECK (period_month = date_trunc('month', period_month)),
                              -- NULL: rows whose date could not be parsed
    document_type             text NOT NULL,
    control_line_count        integer,          -- NULL when the control file has no row
    control_quantity          bigint,
    control_net_amount        numeric(16, 2),
    raw_line_count            integer NOT NULL,
    raw_quantity              bigint NOT NULL,
    raw_net_amount            numeric(16, 2) NOT NULL,
    duplicate_line_count      integer NOT NULL,
    duplicate_quantity        bigint NOT NULL,
    duplicate_net_amount      numeric(16, 2) NOT NULL,
    rejected_line_count       integer NOT NULL,
    rejected_quantity         bigint NOT NULL,
    rejected_net_amount       numeric(16, 2) NOT NULL,
    rejected_unparsed_lines   integer NOT NULL,  -- rejected lines without a readable net amount
    rejected_unparsed_quantity_lines integer NOT NULL,
    -- Evidence from the rejected lines' own values, not corrections:
    -- gross - discount of lines whose net amount is unreadable,
    rejected_implied_net_amount numeric(16, 2) NOT NULL,
    -- and (gross - discount) - net of lines where all three are readable.
    rejected_net_arithmetic_gap numeric(16, 2) NOT NULL,
    -- Same for quantities: gross / list price where the quantity is
    -- unreadable, and gross / list price - quantity where both are readable
    -- (only where gross divides exactly by a non-zero price).
    rejected_implied_quantity bigint NOT NULL,
    rejected_quantity_arithmetic_gap bigint NOT NULL,
    loaded_line_count         integer NOT NULL,
    loaded_quantity           bigint NOT NULL,
    loaded_net_amount         numeric(16, 2) NOT NULL,
    accepted_line_count       integer GENERATED ALWAYS AS
                              (raw_line_count - duplicate_line_count - rejected_line_count) STORED,
    accepted_quantity         bigint GENERATED ALWAYS AS
                              (raw_quantity - duplicate_quantity - rejected_quantity) STORED,
    accepted_net_amount       numeric(16, 2) GENERATED ALWAYS AS
                              (raw_net_amount - duplicate_net_amount - rejected_net_amount) STORED,
    -- Should be 0: the ETL loaded exactly what it accepted.
    load_quantity_difference  bigint GENERATED ALWAYS AS
                              (loaded_quantity - (raw_quantity - duplicate_quantity
                                                  - rejected_quantity)) STORED,
    load_net_difference       numeric(16, 2) GENERATED ALWAYS AS
                              (loaded_net_amount - (raw_net_amount - duplicate_net_amount
                                                    - rejected_net_amount)) STORED,
    -- Independent check: what the source system posted, less what was loaded
    -- or explicitly rejected. Altered or unreadable values and rows moved to
    -- another month by a bad date end up here.
    unexplained_line_difference integer GENERATED ALWAYS AS
                              (control_line_count - loaded_line_count - rejected_line_count) STORED,
    unexplained_quantity_difference bigint GENERATED ALWAYS AS
                              (control_quantity - loaded_quantity - rejected_quantity) STORED,
    unexplained_net_difference numeric(16, 2) GENERATED ALWAYS AS
                              (control_net_amount - loaded_net_amount - rejected_net_amount) STORED,
    UNIQUE NULLS NOT DISTINCT (batch_id, period_month, document_type)
);
