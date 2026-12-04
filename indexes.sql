USE pinecrest_library;

CREATE INDEX idx_loan_checkout_catalog
ON LOAN (Checkout_Date, Catalog_ID);

CREATE INDEX idx_loan_return_due
ON LOAN (Return_Date, Due_Date);

CREATE INDEX idx_loan_card_return
ON LOAN (Card_Number, Return_Date);

CREATE INDEX idx_material_genre_lang_year
ON MATERIAL (Genre, Language, Pub_Year);

CREATE INDEX idx_loan_catalog_card
ON LOAN (Catalog_ID, Card_Number);

CREATE FULLTEXT INDEX idx_material_title_fulltext
ON MATERIAL (Title);