-- Creates the warehouse in an empty database. Run as one transaction:
--
--   psql -d <database> -v ON_ERROR_STOP=1 --single-transaction -f sql/init.sql
--
-- The scripts use plain CREATE, so running them against a database that
-- already has these schemas fails on the first statement and the transaction
-- rolls back. Nothing is dropped or replaced.

\ir 01_schemas.sql
\ir 02_load_control.sql
\ir 03_staging.sql
\ir 04_dimensions.sql
\ir 05_facts.sql
\ir 06_reporting.sql
\ir 07_data_quality.sql
