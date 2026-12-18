# Smart Attendance Management System

This project upgrades the supplied Flask/SQLite QR demo into a Flask + local PostgreSQL application. It retains the original blue/navy campus identity and adds a unified Student/Teacher login, separate dashboards, rotating server-issued QR tokens, live attendance lists, and teacher-controlled student session locks.

## What was in the supplied archive

The original project was a small Flask application with separate student and teacher login pages, SQLite (`database.db`), one active plaintext QR token per attendance session, five-second QR refresh, and a unique attendance constraint. The original app did not have a PostgreSQL migration, account locks, CSRF protection, server-revocable login sessions, audit history, or an automated public tunnel. The current code replaces the SQLite runtime with PostgreSQL and includes an optional importer for an existing `database.db`.

## Architecture

```text
Student / Faculty browser
          |
          | HTTPS
          v
     ngrok tunnel
          |
          v
  Local Flask app :5000
          |
          v
  Local PostgreSQL :5432 (loopback only)
```

The browser and backend share one origin through ngrok, so the app does not need a permissive cross-origin CORS policy. PostgreSQL is never exposed through ngrok. The computer must remain powered on and connected for the public URL to work.

## Requirements (Windows 10/11)

1. Python 3.10+ (Python 3.11/3.12 recommended).
2. PostgreSQL 15+ installed locally, with `psql`, `pg_isready`, `pg_dump`, and `pg_restore` available on PATH.
3. ngrok installed and authenticated (`ngrok config add-authtoken YOUR_TOKEN`).
4. PowerShell.

## First-time installation

Open PowerShell in the `Smart_Attendance` project directory:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install --upgrade pip
py -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Generate a secret key:

```powershell
py -c "import secrets; print(secrets.token_urlsafe(48))"
```

Paste the result into `.env` as `SECRET_KEY=...`. Set `DATABASE_URL` to the local PostgreSQL connection string. Example:

```dotenv
SECRET_KEY=your-generated-long-random-secret
DATABASE_URL=postgresql+psycopg://attendance_app:YOUR_DB_PASSWORD@127.0.0.1:5432/smart_attendance
SESSION_COOKIE_SECURE=false
TRUST_PROXY_COUNT=0
```

Create the local database and dedicated database role (run in `psql` as the PostgreSQL administrator; choose a strong password):

```sql
CREATE ROLE attendance_app LOGIN PASSWORD 'YOUR_DB_PASSWORD';
CREATE DATABASE smart_attendance OWNER attendance_app;
```

Do not use the PostgreSQL superuser in the application connection string. Keep PostgreSQL bound to localhost; do not forward port 5432 through ngrok or your router.

Apply the schema and optionally create the supplied demo accounts:

```powershell
py -m flask --app app db upgrade
py scripts/seed_demo.py
```

Demo credentials (change these before any real use):

| Role | Username | Password | ID |
|---|---|---|---|
| Teacher | `teacher` | `teacher123` | T001 |
| Student | `student1` | `student123` | STU001 |
| Student | `student2` | `student123` | STU002 |
| Student | `student3` | `student123` | STU003 |
| Student | `student4` | `student123` | STU004 |
| Student | `student5` | `student123` | STU005 |

The seed script never overwrites an existing username or password.

## Import the old SQLite database (optional)

If you have a previous `database.db` that you want to preserve, copy it into the project root and run:

```powershell
$env:LEGACY_SQLITE_PATH = '.\database.db'
py scripts/migrate_legacy_sqlite.py
```

The importer preserves existing usernames/password hashes and attendance rows where possible. Legacy sessions are imported as ended, and their old plaintext/static QR tokens are intentionally discarded. Make a copy of the SQLite file before importing. Review imported user IDs if you have custom records.

## Run locally

```powershell
py -m flask --app app db upgrade
py app.py
```

Open `http://127.0.0.1:5000`. The health endpoint is `http://127.0.0.1:5000/health`.

## Run publicly through ngrok

In another PowerShell window:

```powershell
ngrok http 5000
```

Open the HTTPS forwarding URL shown by ngrok on the student/teacher phones. The scanner requires a secure context; use the `https://` URL. The app uses relative same-origin URLs, so you do not need to hardcode a temporary ngrok hostname in JavaScript.

For trusted proxy headers, set `TRUST_PROXY_COUNT=1` only when the local app is reachable exclusively through the single ngrok reverse proxy and you understand the proxy topology. The default is `0`. When using the public ngrok endpoint, set `SESSION_COOKIE_SECURE=true` in `.env` and restart Flask. Keep the local `http://127.0.0.1` workflow with `SESSION_COOKIE_SECURE=false` if you need local non-HTTPS cookies. A production deployment should use HTTPS for all access.

## Startup and shutdown automation

The combined PowerShell launcher checks PostgreSQL, applies migrations, starts Flask, starts ngrok, and prints the public HTTPS URL:

```powershell
.\scripts\start_all.ps1
```

It requires `pg_isready` and `ngrok` on PATH and an authenticated ngrok CLI. It records the started process IDs in `.runtime-pids.json`. Stop the Flask/ngrok processes without stopping PostgreSQL:

```powershell
.\scripts\stop_all.ps1
```

Individual scripts are also provided: `start_database.ps1`, `start_backend.ps1`, and `start_ngrok.ps1`.

## Backups and restore

Create a PostgreSQL custom-format backup:

```powershell
.\scripts\backup_db.ps1
```

Restore a backup (this overwrites objects in the configured database; stop the app and make a current backup first):

```powershell
.\scripts\restore_db.ps1 -BackupFile .\backups\smart_attendance_YYYYMMDD_HHMMSS.dump
```

## Attendance and account-lock behaviour

- A teacher starts one active session at a time.
- The backend issues a cryptographically random token; only its SHA-256 hash is stored in PostgreSQL.
- The teacher dashboard sends a CSRF-protected POST request for a new token every five seconds. The previous token is revoked and tokens expire after eight seconds, allowing a small network-delay tolerance while still rotating every five seconds.
- The student identity is taken only from the authenticated server session. A student cannot submit another student's ID.
- A unique database constraint prevents duplicate attendance for the same student/session.
- Attendance creation and the student lock are committed in one database transaction.
- The server checks the lock from PostgreSQL on every authenticated request. The logout endpoint rejects a student logout while any active attendance lock exists. The login route also blocks account switching while locked.
- Ending attendance closes the session, revokes its QR tokens, and releases all locks for that session in a single transaction.
- A teacher can still end the session if a student closes their browser. The website cannot prevent device shutdown, browser closure, OS-level account switching, or clearing browser data; it only blocks application-level logout/account switching.

## Database tables

`users`, `registered_devices`, `webauthn_credentials`, `attendance_sessions`, `qr_tokens`, `attendance_records`, `student_session_locks`, `auth_sessions`, and `audit_logs` are created by the initial migration. Foreign keys, uniqueness constraints, role checks, and indexes are included. Passwords are stored as Werkzeug password hashes. WebAuthn credential storage is provisioned in the schema; a complete browser WebAuthn registration/authentication ceremony is not included in this version and must not be represented as enabled MFA.

## Tests

Install dependencies, configure a test environment, then run:

```powershell
py -m pytest -q
```

The included integration test exercises attendance recording, lock enforcement on logout, and teacher-controlled unlocking against an in-memory SQLite test database. It does not replace testing against your local PostgreSQL instance and actual phones/ngrok.

## Security notes and remaining production work

- Replace all demo passwords and keep `.env` private. Never commit `.env`, database backups, or secrets.
- Flask signed-cookie sessions are backed by revocable `auth_sessions` rows checked server-side; the cookie is HttpOnly and SameSite=Lax. Session records expire after ten hours.
- CSRF protection applies to HTML forms and JSON attendance submission (the scanner sends the CSRF header).
- Rate limiting currently uses a process-local memory store, suitable only for this single-process local setup. Use Redis for multi-worker production deployments.
- The rotating QR is not proof of physical presence. A student could share a live QR image; the removed GPS/geofence requirement is not implemented.
- The schema includes registered-device and WebAuthn credential tables, but device enrolment and WebAuthn ceremonies are not wired into login yet. The app currently uses username/password authentication plus server-managed sessions.
- The included ngrok startup script is for development/demo use. Restrict ngrok access as appropriate, rotate URLs/tokens, and do not expose a debug server to untrusted users. Keep `FLASK_DEBUG=false`.
- The demo dashboard's attendance percentage uses the count of this student's attendance records divided by the count of ended sessions in the database; if your deployment has multiple courses/classes, add per-class enrolment and denominator logic before using the percentage as an official metric.
