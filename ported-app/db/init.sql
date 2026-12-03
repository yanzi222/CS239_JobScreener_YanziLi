\set ON_ERROR_STOP on
\getenv reader_password JOBSCREENER_DB_PASSWORD

CREATE ROLE jobscreener_reader LOGIN PASSWORD :'reader_password';
REVOKE CONNECT, TEMPORARY ON DATABASE jobscreener FROM PUBLIC;
GRANT CONNECT ON DATABASE jobscreener TO jobscreener_reader;
CREATE SCHEMA jobscreener;
GRANT USAGE ON SCHEMA jobscreener TO jobscreener_reader;
