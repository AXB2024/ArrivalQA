-- Runs once, when the database volume is first initialized (against POSTGRES_DB).
-- Creates "<POSTGRES_DB>_test" so integration tests never touch development data.
SELECT format('CREATE DATABASE %I', current_database() || '_test') \gexec
