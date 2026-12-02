CREATE DATABASE IF NOT EXISTS pinecrest_library;

USE pinecrest_library;

CREATE TABLE ZIP_INFO (
    Zip VARCHAR(10) PRIMARY KEY,
    City VARCHAR(100) NOT NULL,
    State CHAR(2) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE MEMBERSHIP_RULES (
    Membership_Type VARCHAR(20) PRIMARY KEY,
    Max_Loans INT NOT NULL,
    Loan_Period_Days INT NOT NULL,
    Daily_Fine_Rate DECIMAL(6,2) NOT NULL,

    CONSTRAINT chk_max_loans
        CHECK (Max_Loans > 0),

    CONSTRAINT chk_loan_period
        CHECK (Loan_Period_Days > 0),

    CONSTRAINT chk_fine_rate
        CHECK (Daily_Fine_Rate >= 0)
) ENGINE=InnoDB;

CREATE TABLE STAFF (
    Employee_ID INT PRIMARY KEY AUTO_INCREMENT,
    F_Name VARCHAR(100) NOT NULL,
    L_Name VARCHAR(100) NOT NULL,
    Email VARCHAR(255) NOT NULL UNIQUE,
    Phone VARCHAR(20),
    Job_Title VARCHAR(100) NOT NULL,
    Hire_Date DATE NOT NULL,
    Password_Hash VARCHAR(255) DEFAULT NULL
) ENGINE=InnoDB;

CREATE TABLE CREATOR (
    Creator_ID INT PRIMARY KEY AUTO_INCREMENT,
    Name VARCHAR(200) NOT NULL,
    Biography TEXT
) ENGINE=InnoDB;

CREATE TABLE SECTION_FLOOR (
    Section VARCHAR(100) PRIMARY KEY,
    Floor INT NOT NULL
) ENGINE=InnoDB;

CREATE TABLE SHELF (
    Shelf_ID INT PRIMARY KEY AUTO_INCREMENT,
    Location_Desc VARCHAR(255) NOT NULL,
    Section VARCHAR(100) NOT NULL,

    -- RESTRICT preserves a section while shelves still reference it.
    CONSTRAINT fk_shelf_section
        FOREIGN KEY (Section)
        REFERENCES SECTION_FLOOR(Section)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE PATRON (
    Card_Number INT PRIMARY KEY AUTO_INCREMENT,
    F_Name VARCHAR(100) NOT NULL,
    L_Name VARCHAR(100) NOT NULL,
    Email VARCHAR(255) NOT NULL UNIQUE,
    Street VARCHAR(255) NOT NULL,
    Zip VARCHAR(10) NOT NULL,
    Membership_Type VARCHAR(20) NOT NULL,
    Join_Date DATE NOT NULL,
    Password_Hash VARCHAR(255) DEFAULT NULL,

    -- RESTRICT prevents deletion of ZIP information still used by patrons.
    CONSTRAINT fk_patron_zip
        FOREIGN KEY (Zip)
        REFERENCES ZIP_INFO(Zip)
        ON DELETE RESTRICT,

    -- RESTRICT prevents deletion of a membership rule while patrons use it.
    CONSTRAINT fk_patron_membership
        FOREIGN KEY (Membership_Type)
        REFERENCES MEMBERSHIP_RULES(Membership_Type)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE PATRON_PHONE (
    Card_Number INT NOT NULL,
    Phone VARCHAR(20) NOT NULL,

    PRIMARY KEY (Card_Number, Phone),

    -- CASCADE removes phone records when their patron is deleted.
    CONSTRAINT fk_phone_patron
        FOREIGN KEY (Card_Number)
        REFERENCES PATRON(Card_Number)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE PUBLISHER (
    Publisher_ID INT PRIMARY KEY AUTO_INCREMENT,
    Name VARCHAR(200) NOT NULL,
    Street VARCHAR(255) NOT NULL,
    Zip VARCHAR(10) NOT NULL,
    Phone VARCHAR(20),
    Website VARCHAR(255),

    -- RESTRICT prevents deletion of ZIP information still used by publishers.
    CONSTRAINT fk_publisher_zip
        FOREIGN KEY (Zip)
        REFERENCES ZIP_INFO(Zip)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE MATERIAL (
    Catalog_ID INT PRIMARY KEY AUTO_INCREMENT,
    Title VARCHAR(255) NOT NULL,
    Pub_Year SMALLINT NOT NULL,
    Genre VARCHAR(100) NOT NULL,
    Language VARCHAR(100) NOT NULL,
    Publisher_ID INT NOT NULL,

    -- Every cataloged material is required to have a valid publication year.
    CONSTRAINT chk_pub_year
        CHECK (Pub_Year BETWEEN 1000 AND 2100),

    -- RESTRICT preserves publisher records while they supply catalog materials.
    CONSTRAINT fk_material_publisher
        FOREIGN KEY (Publisher_ID)
        REFERENCES PUBLISHER(Publisher_ID)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE PHYSICAL_MATERIAL (
    Catalog_ID INT PRIMARY KEY,

    -- CASCADE removes the physical subtype record when its material is deleted.
    CONSTRAINT fk_physical_material
        FOREIGN KEY (Catalog_ID)
        REFERENCES MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE DIGITAL_MATERIAL (
    Catalog_ID INT PRIMARY KEY,

    -- CASCADE removes the digital subtype record when its material is deleted.
    CONSTRAINT fk_digital_material
        FOREIGN KEY (Catalog_ID)
        REFERENCES MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE BOOK (
    Catalog_ID INT PRIMARY KEY,
    ISBN VARCHAR(20) NOT NULL UNIQUE,
    Page_Count INT NOT NULL,
    Format VARCHAR(20) NOT NULL,

    CONSTRAINT chk_book_pages
        CHECK (Page_Count > 0),

    CONSTRAINT chk_book_format
        CHECK (Format IN ('Hardcover', 'Paperback')),

    -- CASCADE removes the book record when its physical subtype record is deleted.
    CONSTRAINT fk_book_physical
        FOREIGN KEY (Catalog_ID)
        REFERENCES PHYSICAL_MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE CD (
    Catalog_ID INT PRIMARY KEY,
    Track_Count INT NOT NULL,
    Duration_Min INT NOT NULL,

    CONSTRAINT chk_cd_tracks
        CHECK (Track_Count > 0),

    CONSTRAINT chk_cd_duration
        CHECK (Duration_Min > 0),

    -- CASCADE removes the CD record when its physical subtype record is deleted.
    CONSTRAINT fk_cd_physical
        FOREIGN KEY (Catalog_ID)
        REFERENCES PHYSICAL_MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE DVD (
    Catalog_ID INT PRIMARY KEY,
    Runtime_Min INT NOT NULL,
    MPAA_Rating VARCHAR(10),
    Region_Code VARCHAR(10),

    CONSTRAINT chk_dvd_runtime
        CHECK (Runtime_Min > 0),

    -- CASCADE removes the DVD record when its physical subtype record is deleted.
    CONSTRAINT fk_dvd_physical
        FOREIGN KEY (Catalog_ID)
        REFERENCES PHYSICAL_MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE E_BOOK (
    Catalog_ID INT PRIMARY KEY,
    File_Format VARCHAR(20) NOT NULL,
    File_Size_MB DECIMAL(10,2) NOT NULL,
    Num_Licenses INT NOT NULL,

    CONSTRAINT chk_ebook_size
        CHECK (File_Size_MB > 0),

    CONSTRAINT chk_ebook_licenses
        CHECK (Num_Licenses >= 0),

    -- CASCADE removes the e-book record when its digital subtype record is deleted.
    CONSTRAINT fk_ebook_digital
        FOREIGN KEY (Catalog_ID)
        REFERENCES DIGITAL_MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE STREAMING (
    Catalog_ID INT PRIMARY KEY,
    Access_URL VARCHAR(500) NOT NULL,
    License_Expiry DATE NOT NULL,
    Max_Streams INT NOT NULL,

    CONSTRAINT chk_max_streams
        CHECK (Max_Streams >= 0),

    -- CASCADE removes the streaming record when its digital subtype record is deleted.
    CONSTRAINT fk_streaming_digital
        FOREIGN KEY (Catalog_ID)
        REFERENCES DIGITAL_MATERIAL(Catalog_ID)
        ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE COPY (
    Catalog_ID INT NOT NULL,
    Copy_Number INT NOT NULL,
    Status VARCHAR(20) NOT NULL DEFAULT 'Available',
    Acquisition_Date DATE NOT NULL,
    `Condition` VARCHAR(50) NOT NULL,
    Shelf_ID INT NOT NULL,

    PRIMARY KEY (Catalog_ID, Copy_Number),

    CONSTRAINT chk_copy_status
        CHECK (Status IN (
            'Available',
            'Checked Out',
            'Lost',
            'Damaged'
        )),

    CONSTRAINT chk_copy_number
        CHECK (Copy_Number > 0),

    -- RESTRICT preserves a physical title while inventory copies reference it.
    CONSTRAINT fk_copy_physical
        FOREIGN KEY (Catalog_ID)
        REFERENCES PHYSICAL_MATERIAL(Catalog_ID)
        ON DELETE RESTRICT,

    -- RESTRICT preserves a shelf while physical copies use it as their home location.
    CONSTRAINT fk_copy_shelf
        FOREIGN KEY (Shelf_ID)
        REFERENCES SHELF(Shelf_ID)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE LOAN (
    Loan_ID BIGINT PRIMARY KEY AUTO_INCREMENT,
    Checkout_Date DATE NOT NULL,
    Due_Date DATE NOT NULL,
    Return_Date DATE,
    Fine_Amount DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    Employee_ID INT NOT NULL,
    Card_Number INT NOT NULL,
    Catalog_ID INT NOT NULL,
    Copy_Number INT NOT NULL,

    CONSTRAINT chk_loan_due_date
        CHECK (Due_Date > Checkout_Date),

    CONSTRAINT chk_loan_return_date
        CHECK (
            Return_Date IS NULL
            OR Return_Date >= Checkout_Date
        ),

    CONSTRAINT chk_loan_fine
        CHECK (Fine_Amount >= 0),

    -- RESTRICT preserves historical loans and the staff member who processed them.
    CONSTRAINT fk_loan_staff
        FOREIGN KEY (Employee_ID)
        REFERENCES STAFF(Employee_ID)
        ON DELETE RESTRICT,

    -- RESTRICT preserves patron loan history.
    CONSTRAINT fk_loan_patron
        FOREIGN KEY (Card_Number)
        REFERENCES PATRON(Card_Number)
        ON DELETE RESTRICT,

    -- RESTRICT preserves circulation history and prevents deleting a loaned copy.
    CONSTRAINT fk_loan_copy
        FOREIGN KEY (Catalog_ID, Copy_Number)
        REFERENCES COPY(Catalog_ID, Copy_Number)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE CREATED_BY (
    Catalog_ID INT NOT NULL,
    Creator_ID INT NOT NULL,
    Role VARCHAR(100) NOT NULL,

    PRIMARY KEY (Catalog_ID, Creator_ID),

    -- CASCADE removes creator associations when their material is deleted.
    CONSTRAINT fk_created_material
        FOREIGN KEY (Catalog_ID)
        REFERENCES MATERIAL(Catalog_ID)
        ON DELETE CASCADE,

    -- RESTRICT preserves creators while catalog associations still reference them.
    CONSTRAINT fk_created_creator
        FOREIGN KEY (Creator_ID)
        REFERENCES CREATOR(Creator_ID)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE RESERVES (
    Reservation_ID BIGINT PRIMARY KEY AUTO_INCREMENT,
    Card_Number INT NOT NULL,
    Catalog_ID INT NOT NULL,
    Reserve_Date DATE NOT NULL,
    Reserve_Status VARCHAR(20) NOT NULL DEFAULT 'Pending',

    CONSTRAINT chk_reserve_status
        CHECK (Reserve_Status IN (
            'Pending',
            'Fulfilled',
            'Cancelled'
        )),

    -- RESTRICT preserves patron reservation history.
    CONSTRAINT fk_reserves_patron
        FOREIGN KEY (Card_Number)
        REFERENCES PATRON(Card_Number)
        ON DELETE RESTRICT,

    -- RESTRICT preserves catalog records referenced by historical reservations.
    CONSTRAINT fk_reserves_material
        FOREIGN KEY (Catalog_ID)
        REFERENCES MATERIAL(Catalog_ID)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE ACCESSES (
    Access_ID BIGINT PRIMARY KEY AUTO_INCREMENT,
    Card_Number INT NOT NULL,
    Catalog_ID INT NOT NULL,
    Access_Start DATETIME NOT NULL,
    Access_End DATETIME,
    Access_Type VARCHAR(20) NOT NULL,

    CONSTRAINT chk_access_type
        CHECK (Access_Type IN ('Download', 'Stream')),

    CONSTRAINT chk_access_dates
        CHECK (
            Access_End IS NULL
            OR Access_End >= Access_Start
        ),

    -- RESTRICT preserves patron digital-access history.
    CONSTRAINT fk_access_patron
        FOREIGN KEY (Card_Number)
        REFERENCES PATRON(Card_Number)
        ON DELETE RESTRICT,

    -- RESTRICT prevents deletion of digital titles with recorded access history.
    CONSTRAINT fk_access_digital
        FOREIGN KEY (Catalog_ID)
        REFERENCES DIGITAL_MATERIAL(Catalog_ID)
        ON DELETE RESTRICT
) ENGINE=InnoDB;

DELIMITER //

CREATE TRIGGER trg_physical_only
BEFORE INSERT ON PHYSICAL_MATERIAL
FOR EACH ROW
BEGIN
    DECLARE parent_id INT;

    SELECT Catalog_ID INTO parent_id
    FROM MATERIAL
    WHERE Catalog_ID = NEW.Catalog_ID
    FOR UPDATE;

    IF EXISTS (
        SELECT 1
        FROM DIGITAL_MATERIAL
        WHERE Catalog_ID = NEW.Catalog_ID
    ) THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Material is already digital';
    END IF;
END//

DELIMITER ;

DELIMITER //

CREATE TRIGGER trg_digital_only
BEFORE INSERT ON DIGITAL_MATERIAL
FOR EACH ROW
BEGIN
    DECLARE parent_id INT;

    SELECT Catalog_ID INTO parent_id
    FROM MATERIAL
    WHERE Catalog_ID = NEW.Catalog_ID
    FOR UPDATE;

    IF EXISTS (
        SELECT 1
        FROM PHYSICAL_MATERIAL
        WHERE Catalog_ID = NEW.Catalog_ID
    ) THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'Material is already physical';
    END IF;
END//

DELIMITER ;

DELIMITER //

CREATE TRIGGER trg_physical_only_update
BEFORE UPDATE ON PHYSICAL_MATERIAL
FOR EACH ROW
BEGIN
    IF NEW.Catalog_ID <> OLD.Catalog_ID THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT =
            'Cannot change physical material Catalog_ID';
    END IF;
END//

DELIMITER ;

DELIMITER //

CREATE TRIGGER trg_digital_only_update
BEFORE UPDATE ON DIGITAL_MATERIAL
FOR EACH ROW
BEGIN
    IF NEW.Catalog_ID <> OLD.Catalog_ID THEN
        SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT =
            'Cannot change digital material Catalog_ID';
    END IF;
END//

DELIMITER ;

-- D3: Enforce at most one active loan per physical copy.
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