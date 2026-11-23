-- Select the existing database in your MySQL client before running this file.
-- Check each column independently so this can also resume a partial migration.
SET @add_patron_hash = IF(
    EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'PATRON' AND COLUMN_NAME = 'Password_Hash'
    ),
    'DO 0',
    'ALTER TABLE PATRON ADD COLUMN Password_Hash VARCHAR(255) DEFAULT NULL'
);
PREPARE add_hash FROM @add_patron_hash;
EXECUTE add_hash;
DEALLOCATE PREPARE add_hash;

SET @add_staff_hash = IF(
    EXISTS (
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'STAFF' AND COLUMN_NAME = 'Password_Hash'
    ),
    'DO 0',
    'ALTER TABLE STAFF ADD COLUMN Password_Hash VARCHAR(255) DEFAULT NULL'
);
PREPARE add_hash FROM @add_staff_hash;
EXECUTE add_hash;
DEALLOCATE PREPARE add_hash;
