
from flask import Flask, render_template, request, redirect, url_for, session
import mysql.connector
from werkzeug.security import generate_password_hash, check_password_hash
import os

app = Flask(__name__)

# SECRET KEY
app.secret_key = os.environ.get(
    "FLASK_SECRET_KEY",
    "bloodconnect-local-development-key-2026"
)


# DATABASE CONNECTION
def get_db_connection():
    mysql_password = os.environ.get("MYSQL_PASSWORD")

    if not mysql_password:
        raise RuntimeError("MYSQL_PASSWORD is missing.")

    return mysql.connector.connect(
        host="127.0.0.1",
        user="root",
        password=mysql_password,
        database="bloodconnect"
    )


# PATIENT DASHBOARD DATA
def get_request_dashboard(request_id, contact_number):
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT *
            FROM blood_requests
            WHERE request_id = %s
            AND contact_number = %s
        """, (request_id, contact_number))

        blood_request = cursor.fetchone()

        if not blood_request:
            return None, None

        cursor.execute("""
            SELECT status, COUNT(*) AS total
            FROM notifications
            WHERE request_id = %s
            GROUP BY status
        """, (request_id,))

        rows = cursor.fetchall()

        response_counts = {
            "Accepted": 0,
            "Pending": 0,
            "Declined": 0
        }

        for row in rows:
            if row["status"] in response_counts:
                response_counts[row["status"]] = row["total"]

        return blood_request, response_counts

    finally:
        cursor.close()
        connection.close()


# HOME PAGE
@app.route("/")
def home():
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("SELECT COUNT(*) AS total FROM donors")
        total_donors = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM blood_requests")
        total_requests = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM notifications")
        total_notifications = cursor.fetchone()["total"]

        cursor.execute("""
            SELECT COUNT(*) AS total
            FROM notifications
            WHERE status = 'Accepted'
        """)
        total_accepted = cursor.fetchone()["total"]

        return render_template(
            "index.html",
            total_donors=total_donors,
            total_requests=total_requests,
            total_notifications=total_notifications,
            total_accepted=total_accepted,
            donor_count=total_donors,
            request_count=total_requests,
            notification_count=total_notifications,
            accepted_count=total_accepted
        )

    finally:
        cursor.close()
        connection.close()


# DONOR REGISTRATION
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":

        name = request.form.get("name", "").strip()
        age = request.form.get("age", "").strip()
        gender = request.form.get("gender", "")
        blood_group = request.form.get("blood_group", "")
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()
        city = request.form.get("city", "").strip()
        address = request.form.get("address", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not all([
            name, age, gender, blood_group,
            phone, city, address, password,
            confirm_password
        ]):
            return "Please fill all required fields."

        if password != confirm_password:
            return "Passwords do not match."

        try:
            age = int(age)
        except ValueError:
            return "Enter a valid age."

        if age < 18 or age > 65:
            return "Donor age must be between 18 and 65."

        if len(password) < 8:
            return "Password must contain at least 8 characters."

        password_hash = generate_password_hash(password)

        connection = get_db_connection()
        cursor = connection.cursor()

        try:
            cursor.execute("""
                INSERT INTO donors
                (name, age, gender, blood_group, phone,
                 email, city, address, password_hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                name, age, gender, blood_group, phone,
                email, city, address, password_hash
            ))

            donor_id = cursor.lastrowid
            connection.commit()

            return render_template(
                "success.html",
                name=name,
                donor_id=donor_id
            )

        except mysql.connector.Error as error:
            connection.rollback()
            return f"Registration error: {error}"

        finally:
            cursor.close()
            connection.close()

    return render_template("register.html")


# DONOR LOGIN
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":

        email_or_phone = request.form.get(
            "identifier", ""
        ).strip()

        password = request.form.get("password", "")

        if not email_or_phone or not password:
            return "Please enter email/phone and password."

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT donor_id, name, password_hash
                FROM donors
                WHERE email = %s OR phone = %s
                LIMIT 1
            """, (email_or_phone, email_or_phone))

            donor = cursor.fetchone()

            if (
                donor
                and donor["password_hash"]
                and check_password_hash(
                    donor["password_hash"], password
                )
            ):
                session["donor_id"] = donor["donor_id"]
                session["donor_name"] = donor["name"]

                return redirect(url_for("notifications"))

            return "Invalid email/phone or password."

        finally:
            cursor.close()
            connection.close()

    return render_template("login.html")


# DONOR NOTIFICATIONS
@app.route("/notifications")
def notifications():
    if "donor_id" not in session:
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT n.notification_id, n.request_id,
                   n.message, n.status, n.is_read, n.created_at
            FROM notifications n
            INNER JOIN blood_requests br
                ON n.request_id = br.request_id
            WHERE n.donor_id = %s
            AND br.status = 'Active'
            ORDER BY n.created_at DESC
        """, (session["donor_id"],))

        notification_list = cursor.fetchall()

        return render_template(
            "notifications.html",
            notifications=notification_list
        )

    finally:
        cursor.close()
        connection.close()


# MARK SINGLE NOTIFICATION AS READ
@app.route("/mark-notification-read/<int:notification_id>", methods=["POST"])
def mark_notification_read(notification_id):
    if "donor_id" not in session:
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor()

    try:
        cursor.execute("""
            UPDATE notifications n
            INNER JOIN blood_requests br
                ON n.request_id = br.request_id
            SET n.is_read = TRUE
            WHERE n.notification_id = %s
            AND n.donor_id = %s
            AND br.status = 'Active'
        """, (notification_id, session["donor_id"]))

        connection.commit()

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("notifications"))


# MARK ALL NOTIFICATIONS AS READ
@app.route("/mark-all-notifications-read", methods=["POST"])
def mark_all_notifications_read():
    if "donor_id" not in session:
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor()

    try:
        cursor.execute("""
            UPDATE notifications n
            INNER JOIN blood_requests br
                ON n.request_id = br.request_id
            SET n.is_read = TRUE
            WHERE n.donor_id = %s
            AND br.status = 'Active'
        """, (session["donor_id"],))

        connection.commit()

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("notifications"))


# ACCEPT OR DECLINE NOTIFICATION
@app.route(
    "/respond-notification/<int:notification_id>",
    methods=["POST"]
)
def respond_notification(notification_id):
    if "donor_id" not in session:
        return redirect(url_for("login"))

    status = request.form.get("response", "")

    if status not in ["Accepted", "Declined"]:
        return "Invalid response."

    connection = get_db_connection()
    cursor = connection.cursor()

    try:
        cursor.execute("""
            UPDATE notifications n
            INNER JOIN blood_requests br
                ON n.request_id = br.request_id
            SET n.status = %s
            WHERE n.notification_id = %s
            AND n.donor_id = %s
            AND n.status = 'Pending'
            AND br.status = 'Active'
        """, (
            status,
            notification_id,
            session["donor_id"]
        ))

        connection.commit()

        return redirect(url_for("notifications"))

    finally:
        cursor.close()
        connection.close()


# DONOR PROFILE
@app.route("/profile")
def profile():
    if "donor_id" not in session:
        return redirect(url_for("login"))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT donor_id, name, age, gender,
                   blood_group, phone, email, city, address
            FROM donors
            WHERE donor_id = %s
        """, (session["donor_id"],))

        donor = cursor.fetchone()

        if not donor:
            session.clear()
            return redirect(url_for("login"))

        return render_template("profile.html", donor=donor)

    finally:
        cursor.close()
        connection.close()


# LOGOUT
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


# BLOOD REQUEST
@app.route("/request-blood", methods=["GET", "POST"])
def request_blood():
    if request.method == "POST":

        patient_name = request.form.get(
            "patient_name", ""
        ).strip()

        blood_group = request.form.get(
            "blood_group", ""
        ).strip()

        units = request.form.get("units", "").strip()
        city = request.form.get("city", "").strip()

        hospital_name = request.form.get(
            "hospital_name", ""
        ).strip()

        contact_number = request.form.get(
            "contact_number", ""
        ).strip()

        additional_details = request.form.get(
            "additional_details", ""
        ).strip()

        if not all([
            patient_name, blood_group, units,
            city, hospital_name, contact_number
        ]):
            return "Please fill all required fields."

        try:
            units = int(units)
        except ValueError:
            return "Enter valid units."

        if units <= 0:
            return "Units must be greater than zero."

        connection = get_db_connection()
        cursor = connection.cursor()

        try:
            cursor.execute("""
                INSERT INTO blood_requests
                (patient_name, blood_group, units, city,
                 hospital_name, contact_number, additional_details)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (
                patient_name, blood_group, units,
                city, hospital_name, contact_number,
                additional_details
            ))

            request_id = cursor.lastrowid

            cursor.execute("""
                SELECT donor_id
                FROM donors
                WHERE blood_group = %s
                AND LOWER(TRIM(city)) = LOWER(TRIM(%s))
            """, (blood_group, city))

            matching_donors = cursor.fetchall()

            message = (
                f"Blood request for {blood_group} "
                f"is available in {city}. "
                "Please check with the hospital."
            )

            # DUPLICATE NOTIFICATION PREVENTION
            for donor in matching_donors:
                cursor.execute("""
                    INSERT INTO notifications
                    (donor_id, request_id, message, status, is_read)
                    VALUES (%s, %s, %s, 'Pending', FALSE)
                    ON DUPLICATE KEY UPDATE
                    notification_id = notification_id
                """, (donor[0], request_id, message))

            connection.commit()

            return render_template(
                "request_success.html",
                request_id=request_id,
                donor_count=len(matching_donors)
            )

        except mysql.connector.Error as error:
            connection.rollback()
            return f"Request error: {error}"

        finally:
            cursor.close()
            connection.close()

    return render_template("request.html")


# FIND DONORS
@app.route("/find-donors", methods=["GET", "POST"])
def find_donors():
    if request.method == "POST":

        blood_group = request.form.get(
            "blood_group", ""
        ).strip()

        city = request.form.get("city", "").strip()

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT donor_id, name, blood_group, city
                FROM donors
                WHERE blood_group = %s
                AND LOWER(TRIM(city)) = LOWER(TRIM(%s))
            """, (blood_group, city))

            donors = cursor.fetchall()

            return render_template(
                "donor_results.html",
                donors=donors,
                blood_group=blood_group,
                city=city
            )

        finally:
            cursor.close()
            connection.close()

    return render_template("find_donors.html")


# PATIENT DASHBOARD
@app.route("/my-request", methods=["GET", "POST"])
def my_request():
    if request.method == "POST":

        request_id = request.form.get(
            "request_id", ""
        ).strip()

        contact_number = request.form.get(
            "contact_number", ""
        ).strip()

        try:
            request_id = int(request_id)
        except ValueError:
            return "Enter a valid Request ID."

        blood_request, response_counts = get_request_dashboard(
            request_id, contact_number
        )

        if not blood_request:
            return (
                "Request not found. "
                "Check your Request ID and contact number."
            )

        return render_template(
            "my_request.html",
            blood_request=blood_request,
            response_counts=response_counts,
            counts=response_counts
        )

    empty_counts = {
        "Accepted": 0,
        "Pending": 0,
        "Declined": 0
    }

    return render_template(
        "my_request.html",
        blood_request=None,
        response_counts=empty_counts,
        counts=empty_counts
    )


# UPDATE PATIENT REQUEST STATUS
@app.route("/update-request-status", methods=["POST"])
def update_request_status():

    request_id = request.form.get(
        "request_id", ""
    ).strip()

    contact_number = request.form.get(
        "contact_number", ""
    ).strip()

    new_status = request.form.get("status", "").strip()

    if new_status not in ["Completed", "Cancelled"]:
        return "Invalid request status."

    try:
        request_id = int(request_id)
    except ValueError:
        return "Invalid Request ID."

    connection = get_db_connection()
    cursor = connection.cursor()

    try:
        cursor.execute("""
            UPDATE blood_requests
            SET status = %s
            WHERE request_id = %s
            AND contact_number = %s
            AND status = 'Active'
        """, (new_status, request_id, contact_number))

        connection.commit()

        if cursor.rowcount == 0:
            return "Request not found or already closed."

    finally:
        cursor.close()
        connection.close()

    blood_request, response_counts = get_request_dashboard(
        request_id, contact_number
    )

    if not blood_request:
        return "Request not found."

    return render_template(
        "my_request.html",
        blood_request=blood_request,
        response_counts=response_counts,
        counts=response_counts,
        status_message=f"Request {new_status} successfully!"
    )

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
