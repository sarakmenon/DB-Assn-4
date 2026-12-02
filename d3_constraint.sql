ALTER TABLE LOAN
ADD COLUMN open_copy VARCHAR(40)
    GENERATED ALWAYS AS (
        IF(
            Return_Date IS NULL,
            CONCAT(Catalog_ID, '#', Copy_Number),
            NULL
        )
    ) STORED,
ADD UNIQUE INDEX uq_one_open_loan (open_copy);