# Delina Traveleri

Django travel-agency management system for orders, payments, back-office finance, and reporting. Supports Nakfa and Dollar currencies with timezone `Africa/Asmara`.

## Requirements

- Python 3.10+
- MySQL 8+

## Local development (Windows)

1. Create and activate a virtual environment:

```bash
python -m venv venv
venv\Scripts\activate
```

2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Copy environment file and adjust if needed:

```bash
copy .env.example .env
```

4. Create the MySQL database (`travel` by default) and run migrations:

```bash
python manage.py migrate
python manage.py setup_permissions
python manage.py ensure_report_permissions
python manage.py createsuperuser
python manage.py collectstatic --noinput
```

5. Run the development server:

```bash
python manage.py runserver
```

Optional: run with Waitress on Windows:

```bash
waitress-serve --port=8000 TravelAgency.wsgi:application
```

## Deploy to PythonAnywhere

### 1. Clone the repository

In a PythonAnywhere Bash console:

```bash
cd ~
git clone https://github.com/delinatesfay/delinatraveleri.git
cd delinatraveleri
```

### 2. Create virtualenv and install packages

```bash
mkvirtualenv --python=/usr/bin/python3.10 delinatraveleri-venv
pip install -r requirements.txt
```

Set the virtualenv name on the **Web** tab.

### 3. Configure the WSGI file

Open the WSGI configuration file from the **Web** tab and use [`deploy/pythonanywhere_wsgi.example.py`](deploy/pythonanywhere_wsgi.example.py) as a template. Replace `YOUR_USERNAME` and all secret values.

### 4. Create MySQL database

On the **Databases** tab, create a MySQL database and copy credentials into the WSGI environment variables (`DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`).

### 5. Static and media file mappings

On the **Web** tab under **Static files**:

| URL | Directory |
|-----|-----------|
| `/static/` | `/home/YOUR_USERNAME/delinatraveleri/staticfiles` |
| `/media/` | `/home/YOUR_USERNAME/delinatraveleri/media` |

WhiteNoise also serves compressed static files from the app; the `/static/` mapping is a useful backup.

### 6. Post-deploy commands

```bash
workon delinatraveleri-venv
cd ~/delinatraveleri
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py setup_permissions
python manage.py ensure_report_permissions
python manage.py createsuperuser
```

### 7. Reload the web app

Click **Reload** on the Web tab.

### 8. Validate production settings

```bash
DJANGO_SETTINGS_MODULE=TravelAgency.settings.production \
DJANGO_SECRET_KEY=test \
DJANGO_ALLOWED_HOSTS=example.com \
python manage.py check --deploy
```

Set real environment variables in the WSGI file before running in production.

## Database backup on PythonAnywhere

The in-app backup feature requires `mysqldump` on the server PATH. On PythonAnywhere, use the **Databases** tab backup feature as the primary method. The backup UI will load on Linux but may show an error if CLI tools are unavailable.

## Project structure

| App | Purpose |
|-----|---------|
| `frontdesk` | Sales, orders, customers, tickets, visas, payments |
| `backdesk` | Expenses, deposits, bank accounts, cash transfers |
| `report` | Sales, cash journal, income statement, petty cash reports |
| `settings_app` | Company info, permissions, database backup/restore |
| `invoice` | Vouchers (URLs currently disabled in root config) |

## Environment variables

| Variable | Description |
|----------|-------------|
| `DJANGO_SECRET_KEY` | Required in production |
| `DJANGO_DEBUG` | `1` for dev, `0` for production |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hostnames |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Comma-separated HTTPS origins (production) |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | MySQL connection |

See [`.env.example`](.env.example) for local defaults.
