import os
import sqlite3
import smtplib
import threading
import time
from email.message import EmailMessage
from io import BytesIO
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from flask import Flask, flash, jsonify, redirect, render_template, request, send_file, url_for
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
DATA_DIR = BASE_DIR / "data"
DEFAULT_DB = DATA_DIR / "portfolio.db"

PROJECTS = [
    {
        "title": "Data Analytics Dashboard",
        "slug": "dashboard",
        "description": "Upload CSV files, clean data with Pandas, and explore trends with dynamic charts.",
        "tech": ["Flask", "Pandas", "Chart.js"],
        "status": "Implemented",
    },
    {
        "title": "Receipt Application",
        "slug": "receipt",
        "description": "Generate downloadable PDF receipts from order details, user will be able to add quantitie.",
        "tech": ["Flask", "Python", "ReportLab"],
        "status": "Implemented",
    },
    {
        "title": "Expense Tracker (Business App)",
        "slug": "expenses",
        "description": "Track business expenses in SQLite and generate category insights with Pandas.",
        "tech": ["Flask", "SQLite", "Pandas"],
        "status": "Implemented",
    },
    {
        "title": "Daily Data Pipeline",
        "slug": "pipeline",
        "description": "Fetch exchange-rate data, clean/store it, and display trend insights.",
        "tech": ["Python", "Pandas", "Scheduling"],
        "status": "Implemented",
    },
    {
        "title": "Machine Learning",
        "slug": "ml-lite",
        "description": "Small regression demo that predicts a value based on user input.",
        "tech": ["Pandas", "NumPy", "Flask"],
        "status": "Optional demo included",
    },
]

PROJECT_TARGETS = {
    "dashboard": "/dashboard",
    "receipt": "/receipt",
    "expenses": "/expenses",
    "pipeline": "/pipeline",
    "ml-lite": "/ml-lite",
}


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key"),
        DATABASE=str(DEFAULT_DB),
        GITHUB_USERNAME=os.environ.get("GITHUB_USERNAME", "octocat"),
        PIPELINE_INTERVAL_SECONDS=int(os.environ.get("PIPELINE_INTERVAL_SECONDS", "86400")),
        CONTACT_RECEIVER=os.environ.get("CONTACT_RECEIVER", "jafrisajjad00@gmail.com"),
        SMTP_HOST=os.environ.get("SMTP_HOST", ""),
        SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
        SMTP_USERNAME=os.environ.get("SMTP_USERNAME", ""),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD", ""),
        SMTP_USE_TLS=os.environ.get("SMTP_USE_TLS", "true").strip().lower() in ("1", "true", "yes", "on"),
        SMTP_SENDER=os.environ.get("SMTP_SENDER", ""),
        ADMIN_ACCESS_KEY=os.environ.get("ADMIN_ACCESS_KEY", ""),
    )

    if test_config:
        app.config.update(test_config)

    UPLOAD_DIR.mkdir(exist_ok=True)
    DATA_DIR.mkdir(exist_ok=True)
    init_db(app.config["DATABASE"])

    @app.route("/")
    def home():
        repos = fetch_github_repos(app.config["GITHUB_USERNAME"], limit=3)
        featured_projects = []
        for project in PROJECTS[:3]:
            enriched = dict(project)
            enriched["target_url"] = PROJECT_TARGETS.get(project["slug"], f"/projects#{project['slug']}")
            featured_projects.append(enriched)
        return render_template("home.html", projects=featured_projects, repos=repos)

    @app.route("/about")
    def about():
        return render_template("about.html")

    @app.route("/skills")
    def skills():
        return render_template("skills.html")

    @app.route("/projects")
    def projects():
        return render_template("projects.html", projects=PROJECTS)

    @app.route("/receipt", methods=["GET", "POST"])
    def receipt():
        if request.method == "POST":
            customer = request.form.get("customer", "Customer").strip() or "Customer"
            item = request.form.get("item", "Service").strip() or "Service"
            quantity_raw = request.form.get("quantity", "1").strip()
            price_raw = request.form.get("price", "0").strip()

            try:
                quantity = max(int(quantity_raw), 1)
                price = max(float(price_raw), 0.0)
            except ValueError:
                flash("Quantity must be an integer and price must be numeric.", "error")
                return redirect(url_for("receipt"))

            preview_url = url_for(
                "receipt_file",
                customer=customer,
                item=item,
                quantity=quantity,
                price=price,
            )
            download_url = url_for(
                "receipt_file",
                customer=customer,
                item=item,
                quantity=quantity,
                price=price,
                download=1,
            )

            return render_template(
                "receipt.html",
                preview_url=preview_url,
                download_url=download_url,
                receipt_data={
                    "customer": customer,
                    "item": item,
                    "quantity": quantity,
                    "price": round(price, 2),
                },
            )

        return render_template("receipt.html", preview_url=None, download_url=None, receipt_data=None)

    @app.route("/receipt/file")
    def receipt_file():
        customer = request.args.get("customer", "Customer").strip() or "Customer"
        item = request.args.get("item", "Service").strip() or "Service"
        quantity_raw = request.args.get("quantity", "1").strip()
        price_raw = request.args.get("price", "0").strip()

        try:
            quantity = max(int(quantity_raw), 1)
            price = max(float(price_raw), 0.0)
        except ValueError:
            return "Invalid receipt query parameters.", 400

        pdf_buffer = build_receipt_pdf(customer=customer, item=item, quantity=quantity, price=price)
        safe_customer = "".join(ch for ch in customer if ch.isalnum() or ch in ("-", "_")) or "customer"
        filename = f"receipt_{safe_customer}.pdf"

        should_download = request.args.get("download", "0") == "1"
        return send_file(
            pdf_buffer,
            as_attachment=should_download,
            download_name=filename,
            mimetype="application/pdf",
        )

    @app.route("/dashboard", methods=["GET", "POST"])
    def dashboard():
        if request.method == "POST":
            uploaded = request.files.get("dataset")
            if not uploaded or uploaded.filename == "":
                flash("Please upload a CSV file.", "error")
                return redirect(url_for("dashboard"))

            raw_path = UPLOAD_DIR / "latest_raw.csv"
            cleaned_path = UPLOAD_DIR / "latest_cleaned.csv"
            uploaded.save(raw_path)

            try:
                df = pd.read_csv(raw_path)
                cleaned_df = clean_dataframe(df)
                cleaned_df.to_csv(cleaned_path, index=False)
                flash("Dataset uploaded and cleaned successfully.", "success")
            except Exception as exc:
                flash(f"Could not process CSV: {exc}", "error")
                return redirect(url_for("dashboard"))

            return redirect(url_for("dashboard"))

        cleaned_path = UPLOAD_DIR / "latest_cleaned.csv"
        if not cleaned_path.exists():
            return render_template("dashboard.html", has_data=False)

        df = pd.read_csv(cleaned_path)
        filter_column = request.args.get("filter_column", "")
        filter_value = request.args.get("filter_value", "")
        selected_numeric = request.args.get("numeric_column", "")

        if filter_column and filter_column in df.columns and filter_value:
            df = df[df[filter_column].astype(str).str.contains(filter_value, case=False, na=False)]

        chart_data = build_chart_data(df, selected_numeric)
        summary = {
            "rows": int(df.shape[0]),
            "columns": int(df.shape[1]),
            "missing_values": int(df.isna().sum().sum()),
            "numeric_columns": int(len(df.select_dtypes(include="number").columns)),
        }

        return render_template(
            "dashboard.html",
            has_data=True,
            summary=summary,
            preview=df.head(15).to_dict(orient="records"),
            columns=list(df.columns),
            numeric_columns=chart_data["numeric_columns"],
            selected_numeric=chart_data["selected_numeric"],
            line_labels=chart_data["line_labels"],
            line_values=chart_data["line_values"],
            bar_labels=chart_data["bar_labels"],
            bar_values=chart_data["bar_values"],
            filter_column=filter_column,
            filter_value=filter_value,
        )

    @app.route("/github")
    def github():
        username = request.args.get("username", app.config["GITHUB_USERNAME"]).strip() or app.config["GITHUB_USERNAME"]
        repos = fetch_github_repos(username=username, limit=12)
        return render_template("github.html", username=username, repos=repos)

    @app.route("/contact", methods=["GET", "POST"])
    def contact():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip()
            message = request.form.get("message", "").strip()
            if not name or not email or not message:
                flash("All fields are required.", "error")
                return redirect(url_for("contact"))

            created_at = datetime.now(timezone.utc).isoformat()
            with get_connection(app.config["DATABASE"]) as conn:
                conn.execute(
                    "INSERT INTO contacts (name, email, message, created_at) VALUES (?, ?, ?, ?)",
                    (name, email, message, created_at),
                )
                conn.commit()

            email_sent, email_reason = send_contact_notification(
                app.config,
                name=name,
                sender_email=email,
                message=message,
                created_at=created_at,
            )

            if email_sent:
                flash("Thanks! Your message has been received and sent to my inbox.", "success")
            else:
                flash("Thanks! Your message has been received and saved.", "success")
                if email_reason and email_reason != "SMTP not configured":
                    flash(f"Email forwarding failed: {email_reason}", "error")
            return redirect(url_for("contact"))

        return render_template("contact.html")

    @app.route("/admin/contacts")
    def admin_contacts():
        configured_key, provided_key, authorized = is_admin_request_allowed(app)
        if not authorized:
            return "Unauthorized. Provide a valid admin key.", 403

        with get_connection(app.config["DATABASE"]) as conn:
            contacts_df = pd.read_sql_query(
                "SELECT id, name, email, message, created_at FROM contacts ORDER BY id DESC LIMIT 300",
                conn,
            )

        return render_template(
            "admin_contacts.html",
            contacts=contacts_df.to_dict(orient="records"),
            total=int(contacts_df.shape[0]),
            protected=bool(configured_key),
            admin_key=provided_key,
        )

    @app.post("/admin/contacts/delete/<int:contact_id>")
    def admin_contacts_delete(contact_id):
        _, _, authorized = is_admin_request_allowed(app)
        if not authorized:
            return "Unauthorized. Provide a valid admin key.", 403

        with get_connection(app.config["DATABASE"]) as conn:
            result = conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))
            conn.commit()

        if result.rowcount:
            flash("Message deleted.", "success")
        else:
            flash("Message not found or already deleted.", "error")

        redirect_key = request.values.get("key", "").strip()
        if redirect_key:
            return redirect(url_for("admin_contacts", key=redirect_key))
        return redirect(url_for("admin_contacts"))

    @app.route("/expenses", methods=["GET", "POST"])
    def expenses():
        if request.method == "POST":
            date = request.form.get("date", "").strip() or datetime.now(timezone.utc).date().isoformat()
            category = request.form.get("category", "General").strip() or "General"
            note = request.form.get("note", "").strip()
            amount_raw = request.form.get("amount", "0").strip()

            try:
                amount = float(amount_raw)
            except ValueError:
                flash("Amount must be a valid number.", "error")
                return redirect(url_for("expenses"))

            with get_connection(app.config["DATABASE"]) as conn:
                conn.execute(
                    "INSERT INTO expenses (date, category, amount, note) VALUES (?, ?, ?, ?)",
                    (date, category, amount, note),
                )
                conn.commit()
            flash("Expense added.", "success")
            return redirect(url_for("expenses"))

        with get_connection(app.config["DATABASE"]) as conn:
            expenses_df = pd.read_sql_query("SELECT * FROM expenses ORDER BY date DESC, id DESC", conn)

        total = float(expenses_df["amount"].sum()) if not expenses_df.empty else 0.0
        category_totals = (
            expenses_df.groupby("category", as_index=False)["amount"].sum().sort_values("amount", ascending=False)
            if not expenses_df.empty
            else pd.DataFrame(columns=["category", "amount"])
        )

        return render_template(
            "expenses.html",
            expenses=expenses_df.head(30).to_dict(orient="records"),
            total=total,
            cat_labels=category_totals["category"].tolist(),
            cat_values=[round(float(value), 2) for value in category_totals["amount"].tolist()],
        )

    @app.route("/pipeline")
    def pipeline():
        with get_connection(app.config["DATABASE"]) as conn:
            pipeline_df = pd.read_sql_query("SELECT * FROM pipeline_data ORDER BY entry_date ASC", conn)

        return render_template(
            "pipeline.html",
            entries=pipeline_df.tail(20).to_dict(orient="records"),
            labels=pipeline_df["entry_date"].tolist() if not pipeline_df.empty else [],
            usd_values=pipeline_df["usd_to_bdt"].round(4).tolist() if not pipeline_df.empty else [],
            eur_values=pipeline_df["eur_to_bdt"].round(4).tolist() if not pipeline_df.empty else [],
        )

    @app.route("/pipeline/run", methods=["POST"])
    def pipeline_run():
        inserted = run_pipeline_once(app.config["DATABASE"])
        if inserted:
            flash("Pipeline executed and new data stored.", "success")
        else:
            flash("Pipeline executed but entry for today already exists.", "error")
        return redirect(url_for("pipeline"))

    @app.route("/ml-lite", methods=["GET", "POST"])
    def ml_lite():
        prediction = None
        if request.method == "POST":
            try:
                years_exp = float(request.form.get("years_exp", "0"))
                projects_done = float(request.form.get("projects_done", "0"))
                prediction = round(simple_regression_predict(years_exp, projects_done), 2)
            except ValueError:
                flash("Please provide numeric inputs.", "error")
        return render_template("ml_lite.html", prediction=prediction)

    @app.post("/api/analyze")
    def analyze_dataset():
        df = None

        uploaded = request.files.get("dataset")
        if uploaded and uploaded.filename:
            df = pd.read_csv(uploaded)
        elif request.is_json:
            payload = request.get_json(silent=True) or {}
            records = payload.get("records", [])
            if isinstance(records, list):
                df = pd.DataFrame(records)

        if df is None or df.empty:
            return jsonify({"error": "No dataset provided. Send multipart file 'dataset' or JSON {records:[...]}"}), 400

        df = clean_dataframe(df)
        numeric_df = df.select_dtypes(include="number")
        correlation = numeric_df.corr().fillna(0).round(4).to_dict() if not numeric_df.empty else {}

        return jsonify(
            {
                "rows": int(df.shape[0]),
                "columns": int(df.shape[1]),
                "column_types": {column: str(dtype) for column, dtype in df.dtypes.items()},
                "statistics": df.describe(include="all").fillna("").to_dict(),
                "correlation": correlation,
            }
        )

    return app


def init_db(database_path):
    with get_connection(database_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                category TEXT NOT NULL,
                amount REAL NOT NULL,
                note TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pipeline_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_date TEXT NOT NULL UNIQUE,
                usd_to_bdt REAL NOT NULL,
                eur_to_bdt REAL NOT NULL,
                source TEXT NOT NULL
            )
            """
        )
        conn.commit()


@contextmanager
def get_connection(database_path):
    conn = sqlite3.connect(database_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def clean_dataframe(df):
    cleaned = df.copy()
    cleaned.columns = [str(col).strip().lower().replace(" ", "_") for col in cleaned.columns]
    cleaned = cleaned.drop_duplicates()

    for column in cleaned.columns:
        if pd.api.types.is_numeric_dtype(cleaned[column]):
            median_value = cleaned[column].median()
            cleaned[column] = cleaned[column].fillna(median_value)
        else:
            cleaned[column] = cleaned[column].astype(str).str.strip().replace({"": "Unknown", "nan": "Unknown"})

    return cleaned


def build_chart_data(df, selected_numeric):
    numeric_cols = df.select_dtypes(include="number").columns.tolist()
    selected = selected_numeric if selected_numeric in numeric_cols else (numeric_cols[0] if numeric_cols else "")

    if selected:
        line_labels = [str(idx) for idx in range(1, len(df) + 1)]
        line_values = [round(float(value), 4) for value in df[selected].tolist()]
    else:
        line_labels, line_values = [], []

    category_cols = [column for column in df.columns if column not in numeric_cols]
    if category_cols:
        category = category_cols[0]
        grouped = df[category].astype(str).value_counts().head(10)
        bar_labels = grouped.index.tolist()
        bar_values = grouped.values.tolist()
    else:
        bar_labels, bar_values = [], []

    return {
        "numeric_columns": numeric_cols,
        "selected_numeric": selected,
        "line_labels": line_labels,
        "line_values": line_values,
        "bar_labels": bar_labels,
        "bar_values": bar_values,
    }


def fetch_github_repos(username, limit=6):
    url = f"https://api.github.com/users/{username}/repos"
    try:
        response = requests.get(url, timeout=8)
        response.raise_for_status()
        repos = response.json()
        repos = sorted(repos, key=lambda repo: repo.get("stargazers_count", 0), reverse=True)
        return [
            {
                "name": repo.get("name"),
                "description": repo.get("description") or "No description",
                "stars": repo.get("stargazers_count", 0),
                "url": repo.get("html_url"),
            }
            for repo in repos[:limit]
        ]
    except requests.RequestException:
        return []


def is_admin_request_allowed(app):
    configured_key = (app.config.get("ADMIN_ACCESS_KEY") or "").strip()
    provided_key = request.values.get("key", "").strip()
    authorized = (not configured_key) or (provided_key == configured_key)
    return configured_key, provided_key, authorized


def send_contact_notification(config, name, sender_email, message, created_at):
    smtp_host = (config.get("SMTP_HOST") or "").strip()
    smtp_username = (config.get("SMTP_USERNAME") or "").strip()
    smtp_password = (config.get("SMTP_PASSWORD") or "").strip()
    contact_receiver = (config.get("CONTACT_RECEIVER") or "").strip()

    # Keep contact form usable even if SMTP is not configured yet.
    if not all([smtp_host, smtp_username, smtp_password, contact_receiver]):
        return False, "SMTP not configured"

    smtp_port = int(config.get("SMTP_PORT") or 587)
    smtp_use_tls = bool(config.get("SMTP_USE_TLS", True))
    smtp_sender = (config.get("SMTP_SENDER") or smtp_username).strip()

    email_msg = EmailMessage()
    email_msg["Subject"] = f"New portfolio contact: {name}"
    email_msg["From"] = smtp_sender
    email_msg["To"] = contact_receiver
    email_msg["Reply-To"] = sender_email
    email_msg.set_content(
        "\n".join(
            [
                "New message from your portfolio contact form.",
                "",
                f"Name: {name}",
                f"Email: {sender_email}",
                f"Submitted At (UTC): {created_at}",
                "",
                "Message:",
                message,
            ]
        )
    )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as smtp:
            smtp.ehlo()
            if smtp_use_tls:
                smtp.starttls()
                smtp.ehlo()
            smtp.login(smtp_username, smtp_password)
            smtp.send_message(email_msg)
        return True, ""
    except (smtplib.SMTPException, OSError) as exc:
        return False, str(exc)


def run_pipeline_once(database_path):
    today = datetime.now(timezone.utc).date().isoformat()

    with get_connection(database_path) as conn:
        existing = conn.execute("SELECT id FROM pipeline_data WHERE entry_date = ?", (today,)).fetchone()
        if existing:
            return False

    usd_to_bdt, eur_to_bdt, source = fetch_exchange_data()
    entry = pd.DataFrame(
        [
            {
                "entry_date": today,
                "usd_to_bdt": usd_to_bdt,
                "eur_to_bdt": eur_to_bdt,
                "source": source,
            }
        ]
    )

    entry["usd_to_bdt"] = pd.to_numeric(entry["usd_to_bdt"], errors="coerce").fillna(0.0)
    entry["eur_to_bdt"] = pd.to_numeric(entry["eur_to_bdt"], errors="coerce").fillna(0.0)

    with get_connection(database_path) as conn:
        entry.to_sql("pipeline_data", conn, if_exists="append", index=False)
    return True


def fetch_exchange_data():
    # Pull live data; fallback values keep the pipeline demo usable offline.
    try:
        response = requests.get("https://open.er-api.com/v6/latest/USD", timeout=8)
        response.raise_for_status()
        payload = response.json()
        rates = payload.get("rates", {})
        bdt = float(rates.get("BDT", 121.0))
        eur = float(rates.get("EUR", 0.92))
        eur_to_bdt = bdt / eur if eur else 0.0
        return bdt, eur_to_bdt, "open.er-api.com"
    except requests.RequestException:
        return 121.0, 131.5, "fallback"


def simple_regression_predict(years_exp, projects_done):
    training_df = pd.DataFrame(
        {
            "years_exp": [0.5, 1, 2, 3, 4, 5, 6, 8],
            "projects_done": [1, 2, 4, 6, 7, 9, 12, 15],
            "score": [40, 48, 58, 68, 76, 85, 92, 99],
        }
    )

    # Lightweight linear model using least squares without external ML dependencies.
    x1 = training_df["years_exp"].to_numpy()
    x2 = training_df["projects_done"].to_numpy()
    y = training_df["score"].to_numpy()
    ones = pd.Series([1] * len(training_df)).to_numpy()
    design = pd.DataFrame({"x1": x1, "x2": x2, "bias": ones}).to_numpy()
    coeffs = np.linalg.lstsq(design, y, rcond=None)[0]
    return (coeffs[0] * years_exp) + (coeffs[1] * projects_done) + coeffs[2]


def build_receipt_pdf(customer, item, quantity, price):
    subtotal = round(quantity * price, 2)
    tax = round(subtotal * 0.1, 2)
    total = round(subtotal + tax, 2)

    pdf_buffer = BytesIO()
    pdf = canvas.Canvas(pdf_buffer, pagesize=A4)
    _, height = A4

    pdf.setTitle("Portfolio Demo Receipt")
    pdf.setFont("Helvetica-Bold", 20)
    pdf.drawString(50, height - 70, "Portfolio Demo Receipt")

    pdf.setFont("Helvetica-Oblique", 9)
    pdf.setFillColorRGB(0.45, 0.15, 0.15)
    pdf.drawString(50, height - 88, "Demo only - Not valid for legal, tax, or accounting use")
    pdf.setFillColorRGB(0, 0, 0)

    pdf.setFont("Helvetica", 11)
    pdf.drawString(50, height - 114, f"Receipt Date: {datetime.now(timezone.utc).date().isoformat()}")
    pdf.drawString(50, height - 132, f"Customer: {customer}")
    pdf.drawString(50, height - 150, "Created from Python Portfolio - PDF Receipt App")

    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(50, height - 192, "Item")
    pdf.drawString(310, height - 192, "Qty")
    pdf.drawString(390, height - 192, "Unit Price")
    pdf.drawString(500, height - 192, "Total")
    pdf.line(50, height - 198, 550, height - 198)

    pdf.setFont("Helvetica", 11)
    pdf.drawString(50, height - 220, item)
    pdf.drawString(310, height - 220, str(quantity))
    pdf.drawString(390, height - 220, f"{price:.2f}")
    pdf.drawString(500, height - 220, f"{subtotal:.2f}")

    pdf.line(320, height - 272, 550, height - 272)
    pdf.drawString(390, height - 292, "Tax (10%):")
    pdf.drawString(500, height - 292, f"{tax:.2f}")
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(390, height - 314, "Grand Total:")
    pdf.drawString(500, height - 314, f"{total:.2f}")

    pdf.setFont("Helvetica-Oblique", 10)
    pdf.drawString(50, height - 360, "Portfolio owner: Sajjad | Flask + Python + ReportLab")

    pdf.showPage()
    pdf.save()
    pdf_buffer.seek(0)
    return pdf_buffer


def start_pipeline_scheduler(app):
    interval = app.config["PIPELINE_INTERVAL_SECONDS"]

    def loop():
        while True:
            time.sleep(interval)
            try:
                run_pipeline_once(app.config["DATABASE"])
            except Exception:
                # Keep scheduler alive even if one cycle fails.
                pass

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()


app = create_app()


if __name__ == "__main__":
    run_pipeline_once(app.config["DATABASE"])
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not app.debug:
        start_pipeline_scheduler(app)
    app.run(debug=True)