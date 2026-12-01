CREATE SCHEMA staging;    -- source files as received, all values as text
CREATE SCHEMA warehouse;  -- validated dimensions, facts and load control
CREATE SCHEMA reporting;  -- views read by Power BI

-- Needed for the no-overlap constraint on standard cost validity periods.
CREATE EXTENSION IF NOT EXISTS btree_gist;
