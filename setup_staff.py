import argparse
import sys
from getpass import getpass

import bcrypt
from mysql.connector import Error

from db import connect, initialize_staff_hash


def initialize_staff(email, password):
    password_bytes = password.encode("utf-8")
    if not 8 <= len(password_bytes) <= 72:
        raise ValueError("Use a password between 8 and 72 UTF-8 bytes.")
    password_hash = bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("ascii")
    with connect() as connection:
        return initialize_staff_hash(connection, email.strip().lower(), password_hash)


def main():
    parser = argparse.ArgumentParser(description="Initialize one existing staff account.")
    parser.add_argument("email", help="Email address of an existing staff account")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.exit(1, "Run staff setup from an interactive terminal.\n")
    password = getpass("New staff password: ")
    if password != getpass("Confirm staff password: "):
        parser.exit(1, "Passwords do not match.\n")
    try:
        if not initialize_staff(args.email, password):
            parser.exit(1, "No matching staff account with an unset password.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except Error as error:
        parser.exit(1, f"Staff setup failed (MySQL error {error.errno}).\n")
    print("Staff password initialized. Select Staff on the login page.")


if __name__ == "__main__":
    main()

