# Pinecrest Library Management System

Pinecrest is a Flask and MySQL application for patron accounts, catalog search, circulation, digital access, and staff reports.

## Quick Start: Fresh Installation

When copying a command block into PowerShell, copy only the lines inside it. The opening ` ```powershell ` and closing ` ``` ` lines are Markdown formatting.

1. **Install the prerequisites.** Use Windows PowerShell, Python 3.13, and MySQL Community Server 8.0 with the `mysql.exe` command-line client. Python 3.13 and MySQL 8.0.46 were used for verification. In the Python installer, add Python to PATH. During MySQL setup, start the server and set a password for the local administrative account. The commands below use `root` on `127.0.0.1:3306`. If your server uses a different host, port, or account, substitute those values in both the MySQL commands and `.env`.

2. **Open PowerShell in the project directory.** Clone or extract the project, open the folder containing `README.md` and `schema.sql` in File Explorer, and enter `powershell` in the address bar. Confirm you are in the right folder:

   ```powershell
   Get-Location
   Get-Item .\schema.sql, .\requirements.txt, .\.env.example
   python --version
   ```

3. **Create and activate a virtual environment.** If the archive includes someone else's `.venv`, move it aside and create your own.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

   If PowerShell blocks activation, use `Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` and retry, if permitted. You can also skip activation and run every subsequent project Python command with `.\.venv\Scripts\python.exe` in place of `python`, including the install command. The requirements file installs Flask, MySQL Connector/Python, bcrypt, and python-dotenv.

4. **Configure `.env`.** From PowerShell, copy the example and write a new secret for this installation:

   ```powershell
   Copy-Item .env.example .env
   $pinecrestSecret = python -c "import secrets; print(secrets.token_hex(32))"
   (Get-Content .env) -replace '^SECRET_KEY=$', "SECRET_KEY=$pinecrestSecret" | Set-Content -Encoding ascii .env
   notepad .env
   ```

   Set `DB_PASSWORD` to your MySQL account password. Keep `DB_NAME=pinecrest_library` and `SESSION_COOKIE_SECURE=false` for this local HTTP setup. The example supplies `DB_HOST=127.0.0.1`, `DB_PORT=3306`, and `DB_USER=root`. Keep the populated `SECRET_KEY` and save the file as `.env`. For passwords with spaces or special characters, use dotenv quoting as needed. Existing process environment variables take precedence over `.env`, including `DB_NAME` and `SECRET_KEY`. Use a clean PowerShell session if you have unrelated overrides, and keep `.env` private.

5. **Load the schema and check migration requirements.** Run this in **PowerShell** from the project directory. `source` is a MySQL client command that reads the file and processes its trigger delimiters.

   ```powershell
   mysql.exe --host=127.0.0.1 --port=3306 --user=root --password --execute="source schema.sql"
   ```

   If PowerShell says `mysql.exe` is not recognized, use the full path. Adjust it if you installed MySQL elsewhere.

   ```powershell
   & "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" --host=127.0.0.1 --port=3306 --user=root --password --execute="source schema.sql"
   ```

   `schema.sql` creates and selects `pinecrest_library`, then creates its tables and triggers. Run it on a fresh installation. If you already have a populated `pinecrest_library`, use a separate MySQL instance for a fresh installation or see [Upgrading an existing database](#upgrading-an-existing-database). The schema includes both `Password_Hash` columns. The authentication migration is for upgrading an older database that lacks those columns. The MySQL account needs permission to create the database, tables, and triggers and to read and write the seeded data.

6. **Populate the database.** Run this in **PowerShell**. The generator takes no arguments and the fresh load requires no interactive confirmation. Allow several minutes and wait for `Data generation completed successfully!`.

   ```powershell
   python generate_data.py
   ```

7. **Verify the tables and row counts.** The generator prints exact row counts for all 22 tables. For an independent check, first open the MySQL client from **PowerShell**:

   ```powershell
   mysql.exe --host=127.0.0.1 --port=3306 --user=root --password --database=pinecrest_library
   ```

   If PowerShell cannot find `mysql.exe`, open the client with the full path:

   ```powershell
   & "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" --host=127.0.0.1 --port=3306 --user=root --password --database=pinecrest_library
   ```

   Then run these **SQL statements at the `mysql>` prompt**:

   ```sql
   SHOW TABLES;
   SELECT 'STAFF' AS table_name, COUNT(*) AS row_count FROM STAFF
   UNION ALL SELECT 'PATRON', COUNT(*) FROM PATRON
   UNION ALL SELECT 'MATERIAL', COUNT(*) FROM MATERIAL
   UNION ALL SELECT 'PHYSICAL_MATERIAL', COUNT(*) FROM PHYSICAL_MATERIAL
   UNION ALL SELECT 'DIGITAL_MATERIAL', COUNT(*) FROM DIGITAL_MATERIAL
   UNION ALL SELECT 'COPY', COUNT(*) FROM COPY
   UNION ALL SELECT 'LOAN', COUNT(*) FROM LOAN
   UNION ALL SELECT 'RESERVES', COUNT(*) FROM RESERVES
   UNION ALL SELECT 'ACCESSES', COUNT(*) FROM ACCESSES;
   SELECT Email FROM STAFF WHERE Email = 'staff0@example.com';
   ```

   Before any app activity, expect 100 staff, 20,000 patrons, 50,000 materials (35,000 physical and 15,000 digital), 100,000 copies, 500,000 loans, 50,000 reservations, and 100,000 digital accesses. Enter `exit` to return to PowerShell.

8. **Initialize a staff login.** In your interactive PowerShell window, run:

   ```powershell
   python setup_staff.py staff0@example.com
   ```

   Enter and confirm a new password of 8 to 72 UTF-8 bytes. The prompts hide what you type. The generator creates this staff account with an unset password, and the setup script only initializes accounts whose password is unset.

9. **Start Flask.** In **PowerShell**, run this from the project directory and leave the terminal open:

    ```powershell
    python -m flask --app app run --host 127.0.0.1 --port 5000
    ```

10. **Try the application.** Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in a browser.

    1. **Register a patron.** Select **Register as a patron**. Enter a name, street address, unused email such as `grader@example.com`, ZIP `75080`, a membership from the dropdown, and a primary phone such as `555-0101`. Set and confirm a password of 8 to 72 UTF-8 bytes.
    2. **Sign in and search.** Choose the **Patron** role and sign in with the new account. Open **Search the catalog**, set **Material type** to **Book**, and enable **Available now**. Open a result to view its details and copies.
    3. **Sign in as staff and check out a copy.** Log out, choose **Staff**, and sign in as `staff0@example.com` with the password from step 8. Find an available book through the same catalog filters and open its details. Select **Checkout** next to an available copy. Enter the new patron's email, select **Find patron and copy**, then select **Confirm Checkout**. Signing back in as the patron shows the new loan under **Current Loans**.
    4. **Open staff reports.** While signed in as staff, choose **Reports**. Select **Top 10 Most-Borrowed Titles**, choose October 2025, and select **Run Report**. You can also try **Loans by Genre and Membership Type** with Science. **Overdue Loans** uses the database date and shows the seeded overdue loans on or after the A2 reference date.

## Running Tests

From the project directory, use the activated virtual environment and the same MySQL connection settings in `.env`. Run these in **PowerShell**:

```powershell
python test_material_specialization.py
python test_b1.py
python test_b2.py
python test_b3.py
python test_b4.py
python test_b5.py
python test_b6.py
```

Each suite creates a randomly named disposable database on the configured MySQL server, uses its own fixtures, and drops that database on exit. The configured account must be able to create and drop databases and create schema objects, including triggers, in those databases. B1 also needs permission to alter the account tables in its disposable database. The tests override `DB_NAME` for their own databases. B1 loads the full dataset and runs the generator twice, so allow several minutes.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `mysql.exe` is not recognized | Use the full-path commands in steps 5 and 7, or add the MySQL installation's `bin` directory to PATH and open a new PowerShell window. |
| MySQL connection refused | Check that the MySQL Windows service is running. `Get-Service *MySQL*` lists matching services. Start the correct service from the Windows Services app if needed, and confirm `DB_HOST` and `DB_PORT` match the server. |
| Access denied for MySQL user | Verify the MySQL user and password with the client login from step 7, then check `DB_USER` and `DB_PASSWORD` in `.env`. Check for process environment overrides and ensure the user has the privileges for the operation. |
| Unknown database | Run the schema import in step 5 before running Python. Check `DB_NAME` and confirm the client and Python point to the same server. |
| Missing Python packages | Activate `.venv` and run `python -m pip install -r requirements.txt`. Use `python -m pip --version` to confirm pip runs from that environment. |
| No staff account password | Run `python setup_staff.py staff0@example.com` after seeding, then choose the **Staff** role on the login page. The command only sets an unset password. |
| Port 5000 is already in use | Stop the other process if it is yours, or start Flask with `python -m flask --app app run --host 127.0.0.1 --port 5001` and open [http://127.0.0.1:5001](http://127.0.0.1:5001). Use a different free port if running the report fixture demo on 5001. |