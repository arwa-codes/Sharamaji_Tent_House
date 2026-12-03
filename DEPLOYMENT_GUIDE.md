# TentFlow · Beginner-Friendly Deployment, Backups & Ownership Guide

This guide walks you step by step through owning, deploying, backing up, and maintaining **TentFlow** (your multi-tenant Tent House Management SaaS) on **GitHub + Render + PostgreSQL**.

---

## 1. Accounts & Services You Need to Own

Create or verify these accounts under **your own email** (never share personal passwords):
1. **GitHub Account** (`https://github.com`) — hosts your source code repository (`arwa-codes/Sharamaji_Tent_House`).
2. **Render Account** (`https://render.com`) — hosts your FastAPI web server and managed PostgreSQL database.
3. **Transactional Email (SMTP) Provider** (required in production for email verification & password resets), e.g.:
   - **Resend** (`smtp.resend.com`), **Brevo** (`smtp-relay.brevo.com`), **Mailgun**, or **Postmark** (Port `587` TLS).
4. *(Optional)* **Custom Domain Registrar** (e.g., Namecheap, Cloudflare, GoDaddy) if you want `app.yourdomain.com` instead of `*.onrender.com`.

---

## 2. Pre-Deployment Checklist (Before Pushing to GitHub)

Run this check inside `Sharamaji_Tent_House/` to confirm no secrets or local customer files are tracked:
```bash
git status
```
Ensure `.env`, `venv/`, `.venv/`, and `data/*.json` **never** appear in `git status`.

---

## 3. Exact Step-by-Step Render Deployment

### Step 1: Push Your Code to GitHub
```bash
cd Sharamaji_Tent_House
git add .gitignore README.md .env.example render.yaml requirements.txt app/ tests/ scripts/ migrate_json_to_db.py migrate_to_multitenant.py DEPLOYMENT_GUIDE.md
git commit -m "Upgrade to multi-tenant TentFlow SaaS with Cherry Cola dark mode"
git push origin main
```

### Step 2: Choose Render PostgreSQL Plan (`Free` vs Paid `Basic-256mb`)
- **Free (`$0/mo`):** 256 MB RAM, 1 GB storage, **expires strictly 30 days after creation** (permanently deleted 14 days after expiration if not upgraded), and has **NO automated backups or Point-in-Time Recovery (PITR)**.
- **Basic-256mb (`$6/mo` + `~$0.30/GB/mo` storage):** Persistent storage with continuous backups / PITR (**3-day retention** on Hobby workspace, **7-day retention** on Pro+ workspace). Upgrade before storing real business data.

### Step 3: Deploy Blueprint on Render
1. Log in to **Render** (`https://dashboard.render.com`).
2. Click **New + → Blueprint**.
3. Connect your GitHub repository `arwa-codes/Sharamaji_Tent_House`.
4. Render reads `render.yaml` and automatically provisions:
   - `tentflow-db` (PostgreSQL 16)
   - `tentflow` (Python Web Service with auto-generated `JWT_SECRET_KEY`, `APP_ENV=production`, and `/api/health` check)

### Step 4: Configure Production SMTP Variables in Render
In Render Dashboard → `tentflow` → **Environment**:
Set your SMTP provider credentials:
- `SMTP_HOST` (e.g. `smtp-relay.brevo.com`)
- `SMTP_PORT` (`587`)
- `SMTP_USER`
- `SMTP_PASSWORD`
- `SMTP_FROM` (e.g. `noreply@yourdomain.com`)

Click **Save Changes** (Render restarts the service cleanly).

### Step 5: Restore Your Existing Sharmaji Data Safely to an Empty Render PostgreSQL DB
Your local database (`T101` and your existing records) is **not** automatically copied when Render creates a fresh cloud database.
1. In Render Dashboard → `tentflow-db` → **Connect**, copy the **External Database URL**.
2. Verify the Render database is empty (no duplicate tenants/users) and restore your Render-compatible (`--no-owner --no-privileges`) SQL dump:
   ```powershell
   & "C:\Users\Lenovo ThinkPad\local_postgres\pgsql\bin\psql.exe" "<YOUR_RENDER_EXTERNAL_DATABASE_URL>" -v ON_ERROR_STOP=1 -f "..\backup_original\pg_backup_render_ready_<TIMESTAMP>.sql"
   ```
   *(Because the dump uses `--no-owner --no-privileges --clean --if-exists`, it works cleanly on Render's `tentflow_user` role and never conflicts with `init_db()` on app startup!)*
   Immediately after restoring, log in and rotate the Owner and Super Admin passwords.

### Step 6: Verify Your Live Deployment
1. Open `https://<your-service>.onrender.com/api/health` → confirm `{"status": "ok", "database": "connected"}`.
2. Open `https://<your-service>.onrender.com/` → verify the TentFlow landing page loads over HTTPS.
3. Log in to **Sharma Ji Tent House** (`T101`), confirm your existing customer, inventory, and booking records appear intact, and immediately update your Owner & Super Admin passwords.

---

## 4. Database Backups & Verified Restore Procedure

### Automated Production Backups
- On Render paid PostgreSQL plans (`basic-256mb`+), Render automatically takes daily snapshots and supports point-in-time/snapshot restores from **Database → Backups**.

### Manual Backup & Local Verification Script
Run anytime from `Sharamaji_Tent_House/`:
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\backup_and_restore_test.ps1
```
This script:
1. Runs `pg_dump` to `..\backup_original\pg_backup_<timestamp>.sql`.
2. Creates a temporary isolated database `sharmaji_restore_verify`.
3. Restores the dump into `sharmaji_restore_verify` (`ON_ERROR_STOP=1`).
4. Compares row counts across all 9 tables (`tenants`, `users`, `customers`, `inventory`, `equipment_units`, `bookings`, `booking_items`, `payments`, `returns`) against the live database.
5. Drops the temporary `sharmaji_restore_verify` database and retains the verified `.sql` backup file.
