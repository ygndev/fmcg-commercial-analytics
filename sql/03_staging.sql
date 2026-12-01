-- One table per source file. Every source column is text and nullable so
-- that any value in the file, valid or not, can be stored as received.
-- source_row_number is the 1-based data row in the file (header excluded).
-- The only constraints are on the load metadata.

CREATE TABLE staging.categories (
    batch_id          bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file       text NOT NULL,
    source_row_number integer NOT NULL,
    ingested_at       timestamptz NOT NULL DEFAULT now(),
    category_code     text,
    category_name     text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);

CREATE TABLE staging.products (
    batch_id          bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file       text NOT NULL,
    source_row_number integer NOT NULL,
    ingested_at       timestamptz NOT NULL DEFAULT now(),
    sku_code          text,
    product_name      text,
    brand_name        text,
    category_code     text,
    pack_size         text,
    units_per_case    text,
    launch_date       text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);

CREATE TABLE staging.standard_costs (
    batch_id           bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file        text NOT NULL,
    source_row_number  integer NOT NULL,
    ingested_at        timestamptz NOT NULL DEFAULT now(),
    sku_code           text,
    valid_from         text,
    valid_to           text,
    standard_unit_cost text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);

CREATE TABLE staging.markets (
    batch_id          bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file       text NOT NULL,
    source_row_number integer NOT NULL,
    ingested_at       timestamptz NOT NULL DEFAULT now(),
    market_code       text,
    market_name       text,
    region            text,
    currency_code     text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);

CREATE TABLE staging.channels (
    batch_id          bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file       text NOT NULL,
    source_row_number integer NOT NULL,
    ingested_at       timestamptz NOT NULL DEFAULT now(),
    channel_code      text,
    channel_name      text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);

CREATE TABLE staging.customers (
    batch_id          bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file       text NOT NULL,
    source_row_number integer NOT NULL,
    ingested_at       timestamptz NOT NULL DEFAULT now(),
    customer_code     text,
    customer_name     text,
    market_code       text,
    channel_code      text,
    customer_tier     text,
    warehouse_code    text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);

CREATE TABLE staging.warehouses (
    batch_id          bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file       text NOT NULL,
    source_row_number integer NOT NULL,
    ingested_at       timestamptz NOT NULL DEFAULT now(),
    warehouse_code    text,
    warehouse_name    text,
    city              text,
    market_code       text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);

CREATE TABLE staging.sales_lines (
    batch_id                 bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file              text NOT NULL,
    source_row_number        integer NOT NULL,
    ingested_at              timestamptz NOT NULL DEFAULT now(),
    document_type            text,
    document_number          text,
    line_number              text,
    document_date            text,
    customer_code            text,
    sku_code                 text,
    warehouse_code           text,
    quantity                 text,
    unit_list_price          text,
    gross_amount             text,
    discount_amount          text,
    net_amount               text,
    unit_standard_cost       text,
    cost_amount              text,
    currency_code            text,
    promotion_code           text,
    original_document_number text,
    original_line_number     text,
    return_reason            text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);

-- Independent totals from the source system, used only for reconciliation.
CREATE TABLE staging.sales_control_totals (
    batch_id          bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file       text NOT NULL,
    source_row_number integer NOT NULL,
    ingested_at       timestamptz NOT NULL DEFAULT now(),
    period_month      text,
    document_type     text,
    line_count        text,
    quantity          text,
    net_amount        text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);

CREATE TABLE staging.inventory_snapshots (
    batch_id          bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file       text NOT NULL,
    source_row_number integer NOT NULL,
    ingested_at       timestamptz NOT NULL DEFAULT now(),
    snapshot_date     text,
    warehouse_code    text,
    sku_code          text,
    opening_qty       text,
    received_qty      text,
    returned_qty      text,
    shipped_qty       text,
    closing_qty       text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);

CREATE TABLE staging.sales_targets (
    batch_id           bigint NOT NULL REFERENCES warehouse.load_batch,
    source_file        text NOT NULL,
    source_row_number  integer NOT NULL,
    ingested_at        timestamptz NOT NULL DEFAULT now(),
    target_month       text,
    market_code        text,
    channel_code       text,
    category_code      text,
    target_net_revenue text,
    target_quantity    text,
    PRIMARY KEY (batch_id, source_file, source_row_number)
);
