\getenv app_password APP_PASSWORD
\getenv migration_password MIGRATION_PASSWORD
CREATE ROLE pacc_app LOGIN PASSWORD :'app_password';
CREATE ROLE pacc_migration LOGIN PASSWORD :'migration_password';
GRANT CREATE ON DATABASE pacc TO pacc_migration;
