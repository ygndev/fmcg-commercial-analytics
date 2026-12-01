-- Amounts are EUR in numeric with two decimals, exactly as in the source
-- files; the CHECKs below repeat the generator's money rules.

-- Effective-dated standard unit cost. valid_to is inclusive; the current
-- cost ends on 9999-12-31. Periods of one product may not overlap.
CREATE TABLE warehouse.product_standard_cost (
    product_key        integer NOT NULL REFERENCES warehouse.dim_product CHECK (product_key > 0),
    valid_from         date NOT NULL,
    valid_to           date NOT NULL,
    standard_unit_cost numeric(12, 2) NOT NULL CHECK (standard_unit_cost >= 0),
    batch_id           bigint NOT NULL REFERENCES warehouse.load_batch,
    PRIMARY KEY (product_key, valid_from),  -- also serves "cost on date" lookups
    CHECK (valid_to >= valid_from),
    EXCLUDE USING gist (product_key WITH =, daterange(valid_from, valid_to, '[]') WITH &&)
);

-- Grain: one invoice line or credit note line.
CREATE TABLE warehouse.fact_sales (
    document_number          text NOT NULL,
    line_number              integer NOT NULL CHECK (line_number > 0),
    document_type            text NOT NULL CHECK (document_type IN ('INV', 'CRN')),
    date_key                 integer NOT NULL REFERENCES warehouse.dim_date,
    customer_key             integer NOT NULL REFERENCES warehouse.dim_customer,
    product_key              integer NOT NULL REFERENCES warehouse.dim_product,
    warehouse_key            integer NOT NULL REFERENCES warehouse.dim_warehouse,
    -- Customer's market and channel on the document date.
    market_key               integer NOT NULL REFERENCES warehouse.dim_market,
    channel_key              integer NOT NULL REFERENCES warehouse.dim_channel,
    quantity                 integer NOT NULL,   -- negative on credit notes
    unit_list_price          numeric(12, 2) NOT NULL CHECK (unit_list_price >= 0),
    gross_amount             numeric(14, 2) NOT NULL,
    discount_amount          numeric(14, 2) NOT NULL,
    net_amount               numeric(14, 2) NOT NULL,
    unit_standard_cost       numeric(12, 2) NOT NULL CHECK (unit_standard_cost >= 0),
    cogs_amount              numeric(14, 2) NOT NULL,
    gross_profit_amount      numeric(14, 2) GENERATED ALWAYS AS (net_amount - cogs_amount) STORED,
    promotion_code           text,
    return_reason            text CHECK (return_reason IN
                                 ('DAMAGED', 'QUALITY', 'OVERSTOCK', 'WRONG_DELIVERY')),
    original_document_number text,
    original_line_number     integer,
    batch_id                 bigint NOT NULL REFERENCES warehouse.load_batch,
    PRIMARY KEY (document_number, line_number),
    -- Deferred so a batch can insert credit notes before their invoices.
    FOREIGN KEY (original_document_number, original_line_number)
        REFERENCES warehouse.fact_sales (document_number, line_number)
        DEFERRABLE INITIALLY DEFERRED,
    CHECK (gross_amount = quantity * unit_list_price),
    CHECK (net_amount = gross_amount - discount_amount),
    CHECK (cogs_amount = quantity * unit_standard_cost),
    -- Invoices sell; credit notes reverse part of one invoice line, so their
    -- quantity and amounts are negative and the discount is reversed too.
    CHECK (CASE document_type
        WHEN 'INV' THEN quantity > 0
            AND discount_amount BETWEEN 0 AND gross_amount
            AND original_document_number IS NULL AND original_line_number IS NULL
            AND return_reason IS NULL
        WHEN 'CRN' THEN quantity < 0
            AND discount_amount BETWEEN gross_amount AND 0
            AND original_document_number IS NOT NULL AND original_line_number IS NOT NULL
            AND return_reason IS NOT NULL AND promotion_code IS NULL
    END)
);
-- Month and date-range reads (reconciliation, partial reloads).
CREATE INDEX fact_sales_date_idx ON warehouse.fact_sales (date_key);
-- Returned quantity per original invoice line, and FK checks when an
-- invoice line is updated or deleted.
CREATE INDEX fact_sales_original_line_idx
    ON warehouse.fact_sales (original_document_number, original_line_number)
    WHERE original_document_number IS NOT NULL;

-- Grain: one SKU in one warehouse at the end of one day. Unknown members are
-- not allowed: two unrecognised SKUs would collapse onto the same key.
CREATE TABLE warehouse.fact_inventory_snapshot (
    date_key           integer NOT NULL REFERENCES warehouse.dim_date,
    warehouse_key      integer NOT NULL REFERENCES warehouse.dim_warehouse CHECK (warehouse_key > 0),
    product_key        integer NOT NULL REFERENCES warehouse.dim_product CHECK (product_key > 0),
    market_key         integer NOT NULL REFERENCES warehouse.dim_market CHECK (market_key > 0),
    opening_quantity   integer NOT NULL CHECK (opening_quantity >= 0),
    received_quantity  integer NOT NULL CHECK (received_quantity >= 0),
    returned_quantity  integer NOT NULL CHECK (returned_quantity >= 0),
    shipped_quantity   integer NOT NULL CHECK (shipped_quantity >= 0),
    closing_quantity   integer NOT NULL CHECK (closing_quantity >= 0),
    unit_standard_cost numeric(12, 2) NOT NULL CHECK (unit_standard_cost >= 0),
    stock_value_amount numeric(14, 2) GENERATED ALWAYS AS
                       (closing_quantity * unit_standard_cost) STORED,
    batch_id           bigint NOT NULL REFERENCES warehouse.load_batch,
    -- date_key first: most reads filter on a date or date range.
    PRIMARY KEY (date_key, warehouse_key, product_key),
    CHECK (opening_quantity + received_quantity + returned_quantity - shipped_quantity
           = closing_quantity)
);

-- Grain: one month x market x channel x category. date_key is the first day
-- of the month. A missing row means no target; a zero target is stored as 0.
CREATE TABLE warehouse.fact_sales_target (
    date_key          integer NOT NULL REFERENCES warehouse.dim_date CHECK (date_key % 100 = 1),
    market_key        integer NOT NULL REFERENCES warehouse.dim_market CHECK (market_key > 0),
    channel_key       integer NOT NULL REFERENCES warehouse.dim_channel CHECK (channel_key > 0),
    category_key      integer NOT NULL REFERENCES warehouse.dim_category CHECK (category_key > 0),
    target_net_amount numeric(14, 2) NOT NULL CHECK (target_net_amount >= 0),
    target_quantity   integer NOT NULL CHECK (target_quantity >= 0),
    batch_id          bigint NOT NULL REFERENCES warehouse.load_batch,
    PRIMARY KEY (date_key, market_key, channel_key, category_key)
);
