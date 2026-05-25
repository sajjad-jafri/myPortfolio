# Python Portfolio (Flask + Pandas)

A personal portfolio web app that demonstrates practical backend and data skills using Flask, Pandas, and SQLite.

## Features

- About page and dynamic projects listing
- CSV analytics dashboard with Pandas cleaning + Chart.js visualizations
- GitHub integration using GitHub REST API
- Contact form with Flask backend + SQLite storage
- REST API endpoint: `POST /api/analyze`
- Business app: Expense tracker with category-level insights
- Advanced project: daily data pipeline (fetch -> clean -> store -> visualize)
- Optional ML-lite demo for prediction workflow

## Project Structure

- `main.py` - Flask app, routes, DB setup, data logic
- `templates/` - Jinja templates for all pages
- `data/portfolio.db` - SQLite DB (created automatically)
- `uploads/` - uploaded/cleaned CSV files (created automatically)

## Quick Start

1. Create and activate a virtual environment.
2. Install dependencies.
3. Run the app.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

Open `http://127.0.0.1:5000`.

## API Usage

### Analyze using JSON

```powershell
curl -X POST http://127.0.0.1:5000/api/analyze -H "Content-Type: application/json" -d "{\"records\":[{\"sales\":120,\"region\":\"A\"},{\"sales\":200,\"region\":\"B\"}]}"
```

### Analyze using CSV file

```powershell
curl -X POST http://127.0.0.1:5000/api/analyze -F "dataset=@sample.csv"
```


## Notes

- Set `GITHUB_USERNAME` to show your own repositories.
- `PIPELINE_INTERVAL_SECONDS` controls scheduler frequency (default: 86400).
- Contact form email forwarding is optional and uses SMTP. Set: `CONTACT_RECEIVER`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS`, `SMTP_SENDER`.
- For Gmail SMTP, use `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, and an App Password (regular account password will not work).
- Admin inbox page: open `/admin/contacts` to view submitted contact queries from SQLite.
- Optional protection: set `ADMIN_ACCESS_KEY` and open `/admin/contacts?key=YOUR_KEY`.
- Local quick link example: `http://127.0.0.1:5000/admin/contacts?key=mySecret123`
- For production deployment, disable debug mode and configure secure secret keys.

