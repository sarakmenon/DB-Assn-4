import hmac
import os
import re
import secrets

import bcrypt
from dotenv import load_dotenv
from flask import (
    Flask, abort, flash, g, make_response, redirect, render_template, request,
    session, url_for,
)
from mysql.connector import Error, errorcode

from db import (
    ACCOUNT_TABLES, CATALOG_LINK_FIELDS, MAX_ACTIVITY_ID, MAX_INT, MAX_LOAN_ID,
    CirculationError, accesses_for, cancel_hold, checkout_copy, checkout_preview,
    connect, end_access, find_returns, genre_membership_report, identifier,
    load_catalog, load_material_detail, login_account, overdue_report,
    patron_loan_dashboard, place_hold, register_patron, registration_memberships,
    registration_zip, reservations_for, return_copy, staff_name, start_access,
    top_borrowed_report,
)

STAFF_REPORT_ENDPOINTS = {"staff_reports", "staff_overdue", "staff_top_borrowed", "staff_genre_membership"}
FIELD_LENGTHS = {
    "first_name": 100, "last_name": 100, "email": 255,
    "street": 255, "zip": 10, "membership": 20,
}
PATRON_ACTIVITY_ENDPOINTS = {
    "patron_reservations", "patron_reservation_create", "patron_reservation_cancel",
    "patron_digital_accesses", "patron_digital_borrow", "patron_digital_stream", "patron_digital_end",
}
DUMMY_HASH = bcrypt.hashpw(b"invalid account", bcrypt.gensalt())


def create_app():
    load_dotenv()
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true",
    )
    if not app.secret_key:
        raise RuntimeError("Set SECRET_KEY in .env before starting Flask.")

    def db():
        if "db" not in g:
            g.db = connect()
        return g.db

    @app.teardown_appcontext
    def close_db(error):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    @app.before_request
    def check_csrf():
        if request.endpoint in PATRON_ACTIVITY_ENDPOINTS:
            if session.get("user_id") is None:
                return redirect(url_for("login"))
            if session.get("role") != "patron":
                abort(403)
        if request.endpoint in STAFF_REPORT_ENDPOINTS or request.endpoint in ("staff_checkout", "staff_return"):
            if session.get("user_id") is None:
                return redirect(url_for("login"))
            if session.get("role") != "staff":
                abort(403)
        cookie = request.cookies.get("pinecrest_csrf", "")
        if request.method == "POST":
            token = request.form.get("csrf_token", "")
            if not cookie or not hmac.compare_digest(cookie.encode(), token.encode()):
                abort(400, "Form expired. Reload the page and try again.")
        g.csrf_token = cookie or secrets.token_urlsafe(32)
        g.set_csrf_cookie = not cookie

    @app.after_request
    def set_csrf_cookie(response):
        if request.endpoint in PATRON_ACTIVITY_ENDPOINTS:
            response.headers["Cache-Control"] = "no-store"
        if request.endpoint in STAFF_REPORT_ENDPOINTS or request.endpoint in ("staff_checkout", "staff_return"):
            response.headers["Cache-Control"] = "no-store"
        if getattr(g, "set_csrf_cookie", False):
            response.set_cookie(
                "pinecrest_csrf", g.csrf_token, httponly=True, samesite="Lax",
                secure=app.config["SESSION_COOKIE_SECURE"],
            )
        return response

    @app.errorhandler(Error)
    def database_error(error):
        app.logger.error("Database operation failed (MySQL error %s)", error.errno)
        if request.endpoint in PATRON_ACTIVITY_ENDPOINTS:
            if error.errno in (errorcode.ER_LOCK_DEADLOCK, errorcode.ER_LOCK_WAIT_TIMEOUT):
                return render_template("base.html", error="The record is busy. Refresh and try again."), 409
            return render_template(
                "base.html", error="The request could not be completed. Check your activity before retrying.",
            ), 503
        if request.endpoint in ("staff_checkout", "staff_return"):
            message = "The circulation transaction failed. Check the current record before retrying."
            status = 503
            if error.errno in (errorcode.ER_LOCK_DEADLOCK, errorcode.ER_LOCK_WAIT_TIMEOUT):
                message = "The record is busy. Search again and retry."
                status = 409
            template = "checkout.html" if request.endpoint == "staff_checkout" else "return_copy.html"
            return render_template(template, error=message), status
        return render_template("base.html", error="The database is unavailable. Try again later."), 503

    @app.get("/")
    def index():
        role = session.get("role")
        return redirect(url_for(f"{role}_dashboard" if role in ACCOUNT_TABLES else "login"))

    @app.route("/register", methods=["GET", "POST"])
    def register():
        connection = db()
        memberships = registration_memberships(connection)
        if request.method == "GET":
            return render_template("register.html", memberships=memberships, fields={}, phones=[""])

        fields = {key: request.form.get(key, "").strip() for key in FIELD_LENGTHS}
        fields["email"] = fields["email"].lower()
        phone_fields = [phone.strip() for phone in request.form.getlist("phone")] or [""]
        phones = [phone for phone in phone_fields if phone]
        password = request.form.get("password", "").encode("utf-8")

        def invalid(message, status=400):
            return render_template(
                "register.html", memberships=memberships, fields=fields,
                phones=phone_fields, error=message,
            ), status

        if any(not fields[key] or len(fields[key]) > size for key, size in FIELD_LENGTHS.items()):
            return invalid("Complete every required field within its length limit.")
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", fields["email"]):
            return invalid("Enter a valid email address.")
        if not 8 <= len(password) <= 72:
            return invalid("Use a password between 8 and 72 UTF-8 bytes.")
        if password != request.form.get("confirm_password", "").encode("utf-8"):
            return invalid("The passwords must match.")
        if not phone_fields[0] or any(
            not re.fullmatch(r"[+0-9(). \-]{1,20}", phone)
            or not re.search(r"[0-9]", phone) for phone in phones
        ):
            return invalid("Enter a valid primary phone number and check any additional numbers.")
        if len(set(phones)) != len(phones):
            return invalid("Enter each phone number only once.")
        if fields["membership"] not in memberships:
            return invalid("Select a valid membership type.")

        zip_code = registration_zip(connection, fields["zip"])
        if zip_code is None:
            return invalid("Enter a ZIP code served by the library.")
        password_hash = bcrypt.hashpw(password, bcrypt.gensalt()).decode("ascii")
        if not register_patron(connection, fields, zip_code, phones, password_hash):
            return invalid("A patron account already uses that email address.", 409)
        return redirect(url_for("login", registered=1))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return render_template("login.html", registered=request.args.get("registered") == "1")

        role = request.form.get("role", "")
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "").encode("utf-8")
        account = None
        if role in ACCOUNT_TABLES and 0 < len(email) <= 255 and 0 < len(password) <= 72:
            account = login_account(db(), role, email)

        stored_hash = account[1] if account else None
        try:
            matches = bcrypt.checkpw(
                password if 0 < len(password) <= 72 else b"invalid input",
                stored_hash.encode("ascii") if stored_hash else DUMMY_HASH,
            )
        except ValueError:
            matches = False
        if not (stored_hash and matches):
            return render_template("login.html", role=role, email=email,
                                   error="Invalid email, password, or account role."), 401

        # Flask signs the entire cookie. Replace the pre-login contents and rotate the form token.
        session.clear()
        session.update(user_id=account[0], role=role)
        g.csrf_token = secrets.token_urlsafe(32)
        g.set_csrf_cookie = True
        return redirect(url_for(f"{role}_dashboard"))

    def dashboard(role):
        user_id = session.get("user_id")
        if user_id is None:
            return redirect(url_for("login"))
        if session.get("role") != role:
            abort(403)
        if role == "patron":
            context = patron_loan_dashboard(db(), user_id, request.args.get("page"))
        else:
            name = staff_name(db(), user_id)
            context = {"name": " ".join(name), "first_name": name[0]} if name else None
        if context is None:
            session.clear()
            return redirect(url_for("login"))
        response = make_response(render_template(f"{role}_dashboard.html", **context))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/patron/dashboard")
    def patron_dashboard():
        return dashboard("patron")

    @app.get("/staff/dashboard")
    def staff_dashboard():
        return dashboard("staff")

    @app.get("/catalog")
    def catalog():
        if session.get("user_id") is None or session.get("role") not in ACCOUNT_TABLES:
            return redirect(url_for("login"))
        context, status = load_catalog(db(), request.args)
        response = make_response(render_template("catalog.html", **context), status)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/catalog/<int:catalog_id>")
    def material_detail(catalog_id):
        if session.get("user_id") is None or session.get("role") not in ACCOUNT_TABLES:
            return redirect(url_for("login"))
        # Build the return link from known query keys and the local catalog endpoint.
        back_params = {key: request.args[key] for key in CATALOG_LINK_FIELDS if key in request.args}
        back_url = url_for("catalog", **back_params)
        detail = load_material_detail(db(), catalog_id)
        if detail is None:
            response = make_response(render_template("material_detail.html", back_url=back_url), 404)
        else:
            response = make_response(render_template("material_detail.html", back_url=back_url, **detail))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/staff/checkout", methods=["GET", "POST"])
    def staff_checkout():
        fields = {key: request.args.get(key, "").strip() for key in ("patron", "material", "copy")}
        try:
            if request.method == "POST":
                card = identifier(request.form.get("card_number", ""), "patron card number")
                catalog_id = identifier(request.form.get("catalog_id", ""), "catalog ID")
                copy_number = identifier(request.form.get("copy_number", ""), "copy number")
                fields = {"patron": str(card), "material": str(catalog_id), "copy": str(copy_number)}
                loan = checkout_copy(db(), session["user_id"], card, catalog_id, copy_number)
                flash(
                    f"Loan #{loan['Loan_ID']} checked out to {loan['F_Name']} {loan['L_Name']} "
                    f"(card {card}, {loan['Membership_Type']}). {loan['Title']}, copy {copy_number}. "
                    f"Checkout date {loan['Checkout_Date']}. Due {loan['Due_Date']}."
                )
                return redirect(url_for("staff_checkout"), code=303)
            preview = checkout_preview(db(), fields["patron"], fields["material"], fields["copy"]) if any(fields.values()) else {}
        except CirculationError as error:
            return render_template("checkout.html", fields=fields, error=str(error)), error.status
        return render_template("checkout.html", fields=fields, **preview)

    @app.route("/staff/return", methods=["GET", "POST"])
    def staff_return():
        fields = {key: request.args.get(key, "").strip() for key in ("loan", "patron", "catalog_id", "copy", "title")}
        try:
            if request.method == "POST":
                loan_id = identifier(request.form.get("loan_id", ""), "loan ID", MAX_LOAN_ID)
                fields = {"loan": str(loan_id)}
                loan = return_copy(db(), loan_id)
                flash(
                    f"Loan #{loan_id} returned for {loan['F_Name']} {loan['L_Name']}. "
                    f"{loan['Title']}, copy {loan['Copy_Number']}. Return date {loan['Return_Date']}. "
                    f"Overdue days {loan['days']}. Fine ${loan['fine']:.2f}. Copy status {loan['Status']}."
                )
                return redirect(url_for("staff_return"), code=303)
            loans = find_returns(db(), fields) if any(fields.values()) else []
        except CirculationError as error:
            return render_template("return_copy.html", fields=fields, error=str(error)), error.status
        return render_template("return_copy.html", fields=fields, loans=loans)

    @app.get("/patron/reservations")
    def patron_reservations():
        return render_template("reservations.html", reservations=reservations_for(db(), session["user_id"]))

    @app.get("/patron/digital-accesses")
    def patron_digital_accesses():
        return render_template("digital_accesses.html", groups=accesses_for(db(), session["user_id"]))

    def patron_action(operation, endpoint, message, raw_id, label, maximum=MAX_INT, *extra):
        try:
            record_id = identifier(raw_id, label, maximum)
            operation(db(), session["user_id"], record_id, *extra)
        except CirculationError as error:
            return render_template("activity_error.html", error=str(error), back_endpoint=endpoint), error.status
        flash(message)
        return redirect(url_for(endpoint), code=303)

    @app.post("/patron/reservations/create")
    def patron_reservation_create():
        return patron_action(place_hold, "patron_reservations", "Your hold was placed.",
                             request.form.get("catalog_id", ""), "catalog ID")

    @app.post("/patron/reservations/<int:reservation_id>/cancel")
    def patron_reservation_cancel(reservation_id):
        return patron_action(cancel_hold, "patron_reservations", "Your hold was cancelled.",
                             str(reservation_id), "reservation ID", MAX_ACTIVITY_ID)

    @app.post("/patron/digital/borrow/<int:catalog_id>")
    def patron_digital_borrow(catalog_id):
        return patron_action(start_access, "patron_digital_accesses", "Your e-book was borrowed.",
                             str(catalog_id), "catalog ID", MAX_INT, "Download")

    @app.post("/patron/digital/stream/<int:catalog_id>")
    def patron_digital_stream(catalog_id):
        return patron_action(start_access, "patron_digital_accesses", "Your streaming session started.",
                             str(catalog_id), "catalog ID", MAX_INT, "Stream")

    @app.post("/patron/digital/<int:access_id>/end")
    def patron_digital_end(access_id):
        return patron_action(end_access, "patron_digital_accesses", "Your digital access ended.",
                             str(access_id), "access ID", MAX_ACTIVITY_ID)

    @app.get("/staff/reports")
    def staff_reports():
        return render_template("staff_reports.html")

    @app.get("/staff/reports/overdue")
    def staff_overdue():
        return render_template("overdue_report.html", **overdue_report(db(), request.args.get("page")))

    @app.get("/staff/reports/top-borrowed")
    def staff_top_borrowed():
        context, status = top_borrowed_report(db(), request.args.get("month"))
        return render_template("top_borrowed_report.html", **context), status

    @app.get("/staff/reports/genre-membership")
    def staff_genre_membership():
        context, status = genre_membership_report(db(), request.args.get("genre"))
        return render_template("genre_membership_report.html", **context), status

    @app.post("/logout")
    def logout():
        session.clear()
        g.csrf_token = secrets.token_urlsafe(32)
        g.set_csrf_cookie = True
        return redirect(url_for("login"))

    return app

