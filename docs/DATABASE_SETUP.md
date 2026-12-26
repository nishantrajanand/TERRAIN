# Database Setup (PostgreSQL + PostGIS on Windows)

MIRROR uses **PostgreSQL** with the **PostGIS** extension, accessed via **SQLAlchemy 2.x** (`psycopg` v3 driver) and **Alembic** migrations. Docker is **not** required.

> **Step 0 Note:** PostgreSQL is optional during Step 0 startup. When unconfigured or offline, `/api/v1/health/database` reports `not_configured` or `unavailable`, and `/api/v1/projects` returns an empty list with `database_connected: false`.

## 1. Install PostgreSQL on Windows

1. Download the official Windows installer from [postgresql.org/download/windows](https://www.postgresql.org/download/windows/) (PostgreSQL 16 or 17 recommended).
2. During installation, note your superuser (`postgres`) password and keep the default port `5432`.
3. When prompted at the end of the installer, launch **Stack Builder** (or run it later from the Start Menu).
4. In Stack Builder, select your PostgreSQL installation -> **Spatial Extensions** -> install **PostGIS** for your PostgreSQL major version.

## 2. Create Database, User, and Enable PostGIS

Open **SQL Shell (psql)** or add PostgreSQL's `bin` folder (e.g. `C:\Program Files\PostgreSQL\17\bin`) to your PATH, then run:

```powershell
psql -U postgres
```

Inside `psql`:

```sql
CREATE USER mirror_user WITH PASSWORD 'replace_with_strong_local_password';
CREATE DATABASE mirror OWNER mirror_user;
\c mirror
CREATE EXTENSION IF NOT EXISTS postgis;
SELECT PostGIS_Version();
\q
```

## 3. Configure `.env`

In `c:\Mirror\.env`:

```env
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=mirror
POSTGRES_USER=mirror_user
POSTGRES_PASSWORD=replace_with_strong_local_password
```

Alternatively, supply a full SQLAlchemy URL via `DATABASE_URL` (takes precedence over individual `POSTGRES_*` variables). Never commit `.env` to Git.

## 4. Run Alembic Migrations

```powershell
cd c:\Mirror\backend
.\.venv\Scripts\Activate.ps1
alembic upgrade head
```

This creates the initial `projects` metadata table (`0001_initial_project_metadata`). No fake city records or geographical measurements are seeded.

## 5. Verify Connection

With the backend running:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/database
```

A healthy database returns `"status": "ok"`, `"connected": true`, and `"postgis_available": true` with the installed `postgis_version`.
