-- Schema is created by the API startup hook. This file enables 2PC on both shards.
ALTER SYSTEM SET max_prepared_transactions = 100;
