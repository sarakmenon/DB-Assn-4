-- B6 report SQL used by mysql-connector-python. Placeholders require bound parameters.

-- Overdue loans: total (bind the current database date).
SELECT COUNT(*) AS total FROM LOAN
WHERE Return_Date IS NULL AND Due_Date < %(today)s;

-- Overdue loans: rows (bind the same date, page size, and offset).
SELECT l.Loan_ID, l.Catalog_ID, l.Copy_Number, l.Checkout_Date, l.Due_Date,
       m.Title, p.Card_Number, p.F_Name, p.L_Name, p.Email, p.Street, p.Zip,
       z.City, z.State, p.Membership_Type,
       DATEDIFF(%(today)s, l.Due_Date) AS overdue_days,
       DATEDIFF(%(today)s, l.Due_Date) * r.Daily_Fine_Rate AS accrued_fine
FROM LOAN l
JOIN MATERIAL m ON m.Catalog_ID = l.Catalog_ID
JOIN PATRON p ON p.Card_Number = l.Card_Number
JOIN ZIP_INFO z ON z.Zip = p.Zip
JOIN MEMBERSHIP_RULES r ON r.Membership_Type = p.Membership_Type
WHERE l.Return_Date IS NULL AND l.Due_Date < %(today)s
ORDER BY l.Due_Date ASC, l.Loan_ID ASC
LIMIT %(limit)s OFFSET %(offset)s;

-- Monthly top 10 (bind the first day of the selected month and the first day of the next month).
SELECT m.Catalog_ID, m.Title, 
    CASE
        WHEN b.Catalog_ID IS NOT NULL THEN 'Book'
        WHEN cd.Catalog_ID IS NOT NULL THEN 'CD'
        WHEN dvd.Catalog_ID IS NOT NULL THEN 'DVD'
        WHEN e.Catalog_ID IS NOT NULL THEN 'E-Book'
        WHEN s.Catalog_ID IS NOT NULL THEN 'Streaming'
        WHEN p.Catalog_ID IS NOT NULL THEN 'Physical'
        WHEN d.Catalog_ID IS NOT NULL THEN 'Digital'
        ELSE 'Unclassified'
    END
 AS material_type, ranked.loan_count
FROM (
    SELECT Catalog_ID, COUNT(*) AS loan_count
    FROM LOAN
    WHERE Checkout_Date >= %s AND Checkout_Date < %s
    GROUP BY Catalog_ID
    ORDER BY loan_count DESC, Catalog_ID ASC
    LIMIT 10
) AS ranked
JOIN MATERIAL m ON m.Catalog_ID = ranked.Catalog_ID

LEFT JOIN PHYSICAL_MATERIAL p ON p.Catalog_ID = m.Catalog_ID
LEFT JOIN DIGITAL_MATERIAL d ON d.Catalog_ID = m.Catalog_ID
LEFT JOIN BOOK b ON b.Catalog_ID = m.Catalog_ID
LEFT JOIN CD cd ON cd.Catalog_ID = m.Catalog_ID
LEFT JOIN DVD dvd ON dvd.Catalog_ID = m.Catalog_ID
LEFT JOIN E_BOOK e ON e.Catalog_ID = m.Catalog_ID
LEFT JOIN STREAMING s ON s.Catalog_ID = m.Catalog_ID

ORDER BY ranked.loan_count DESC, m.Catalog_ID ASC;

-- Genre by membership (bind the chosen genre).
SELECT r.Membership_Type, COALESCE(t.loan_count, 0) AS loan_count,
       SUM(COALESCE(t.loan_count, 0)) OVER () AS total
FROM MEMBERSHIP_RULES r
LEFT JOIN (
    SELECT p.Membership_Type, COUNT(*) AS loan_count
    FROM MATERIAL m
    JOIN LOAN l ON l.Catalog_ID = m.Catalog_ID
    JOIN PATRON p ON p.Card_Number = l.Card_Number
    WHERE m.Genre = %s
    GROUP BY p.Membership_Type
) AS t ON t.Membership_Type = r.Membership_Type
ORDER BY loan_count DESC, r.Membership_Type ASC;

-- Overdue phone batch: one bound placeholder per distinct patron on this page.
-- The following statement shows a page with two distinct patrons.
SELECT Card_Number, Phone FROM PATRON_PHONE
WHERE Card_Number IN (%s, %s) ORDER BY Card_Number, Phone;

-- Genre report dropdown choices.
SELECT DISTINCT Genre FROM MATERIAL ORDER BY Genre;
