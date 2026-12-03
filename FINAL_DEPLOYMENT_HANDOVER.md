# TentFlow · Final Deployment Handover Guide

This beginner-friendly guide walks you through everything needed to deploy **TentFlow** safely to production on **GitHub + Render + PostgreSQL**.

> **Safety Rule:** Steps marked **`[REQUIRES YOUR APPROVAL]`** modify your remote repository, cloud account, or production database. Never run them until you are ready.

---

## 1. Accounts You Need to Own

Create or verify these accounts using **your own email address** (never share passwords or use someone else's account):

1. **GitHub Account** (`https://github.com`)
   - Hosts your source code repository: `arwa-codes/Sharamaji_Tent_House`.
2. **Render Account** (`https://render.com`)
   - Hosts both the **TentFlow Web Service** (`tentflow`) and **Managed PostgreSQL Database** (`tentflow-db`).
3. **SMTP Email Provider Account** (required in production for email verification & password resets)
   - Recommended beginner-friendly options: **Brevo** (`smtp-relay.brevo.com`), **Resend** (`smtp.resend.com`), **Mailgun**, or **Postmark**.
4. *(Optional)* **Domain Registrar** (e.g., Cloudflare, Namecheap, GoDaddy) if you later add a custom domain like `app.tentflow.in`.

---

## 2. Settings You Need to Enter Yourself

Before or during deployment, decide and prepare these values on your own (do not store them in Git):

| Setting | Where You Enter It | Notes |
| --- | --- | --- |
| **PostgreSQL Plan** | `render.yaml` (or Render Dashboard) | Currently `free` (`$0`, expires after 30 days, **no automated backups**). Upgrade to **`basic-256mb`** (`$6/mo` + `~$0.30/GB/mo` storage) for persistent data & PITR backups (**3 days** on Hobby workspace, **7 days** on Pro+). |
| **`SMTP_HOST`** | Render → `tentflow` → Environment | Your email provider's SMTP hostname (e.g. `smtp-relay.brevo.com`). |
| **`SMTP_PORT`** | Render → `tentflow` → Environment | Default `587` (STARTTLS). |
| **`SMTP_USER`** | Render → `tentflow` → Environment | SMTP username from your email provider. |
| **`SMTP_PASSWORD`** | Render → `tentflow` → Environment | SMTP API key or password (secret). |
| **`SMTP_FROM`** | Render → `tentflow` → Environment | Verified sender address (e.g. `noreply@yourdomain.com`). |
| **Super Admin Email** | Your live database (`ADM101`) | Currently `superadmin@tentflow.local` (non-deliverable). Replace with a real email you own that is **different** from any existing tenant owner email. |
| **Production Passwords** | Inside TentFlow after login | Rotate `USR101` (`T101` Sharma Ji Owner) and `ADM101` (Super Admin) passwords immediately after restoring data. |

*(Note: `DATABASE_URL`, `JWT_SECRET_KEY`, `APP_ENV=production`, and `PYTHON_VERSION=3.12.8` are automatically configured by `render.yaml`.)*

---

## 3. How to Configure SMTP Without Exposing Credentials

1. **Never** put `SMTP_PASSWORD` or `SMTP_USER` inside `render.yaml`, `.env.example`, or any file committed to Git.
2. In `render.yaml`, the SMTP variables use `sync: false` — this tells Render to prompt you privately in its encrypted dashboard without storing secrets in Git.
3. For **local testing**, put SMTP credentials only inside your local `.env` file (which is ignored by `.gitignore`):
   ```env
   SMTP_HOST=smtp-relay.brevo.com
   SMTP_PORT=587
   SMTP_USER=your-smtp-user
   SMTP_PASSWORD=your-smtp-secret-key
   SMTP_FROM=verified-sender@yourdomain.com
   ```
4. For **production**, enter those same values inside **Render Dashboard → `tentflow` → Environment → Environment Variables**, then click **Save Changes**.

---

## 4. How to Safely Push the Project to GitHub

1. **Check what Git will include** (verify `.env`, `venv/`, `*.sql`, and `data/*.json` are **NOT** listed):
   ```powershell
   cd Sharamaji_Tent_House
   git status
   ```
2. **Stage and review files carefully** before committing:
   ```powershell
   git add .gitignore README.md .env.example render.yaml requirements.txt app/ tests/ scripts/ migrate_json_to_db.py migrate_to_multitenant.py DEPLOYMENT_GUIDE.md FINAL_DEPLOYMENT_HANDOVER.md MIGRATION_REPORT.md MULTITENANT_MIGRATION_REPORT.md
   git status
   ```
3. **`[REQUIRES YOUR APPROVAL]` Commit and push to GitHub:**
   ```powershell
   git commit -m "Prepare TentFlow multi-tenant SaaS for production deployment"
   git push origin main
   ```

---

## 5. How to Deploy the Render Blueprint

1. **`[REQUIRES YOUR APPROVAL]`** Log in to **Render** (`https://dashboard.render.com`).
2. Click **New + → Blueprint**.
3. Connect your GitHub account and select repository **`arwa-codes/Sharamaji_Tent_House`**.
4. Review the Blueprint resources from `render.yaml`:
   - PostgreSQL database: **`tentflow-db`** (database `tentflow`, user `tentflow_user`)
   - Python web service: **`tentflow`** (health check `/api/health`)
5. Click **Apply** to create the database and deploy the web service.
6. When prompted (or under `tentflow` → **Environment**), enter your `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, and `SMTP_FROM`, then save.

---

## 6. How to Restore the Verified Database Backup into an Empty Production Database

Your verified, Render-compatible backup (`--no-owner --no-privileges --clean --if-exists`) is stored securely outside Git at:
`..\backup_original\pg_backup_render_ready_20261204_004541.sql`

1. In **Render Dashboard → `tentflow-db` → Connect**, copy the **External Database URL**.
2. **`[REQUIRES YOUR APPROVAL]`** Confirm the production database has no existing business data you would overwrite (`SELECT COUNT(*) FROM tenants;` — if it is a fresh Render DB, `tenants` has `0` rows):
   ```powershell
   & "C:\Users\Lenovo ThinkPad\local_postgres\pgsql\bin\psql.exe" "<YOUR_RENDER_EXTERNAL_DATABASE_URL>" -c "\dt"
   ```
3. **`[REQUIRES YOUR APPROVAL]`** Restore the verified SQL backup into the empty Render PostgreSQL database:
   ```powershell
   & "C:\Users\Lenovo ThinkPad\local_postgres\pgsql\bin\psql.exe" "<YOUR_RENDER_EXTERNAL_DATABASE_URL>" -v ON_ERROR_STOP=1 -f "..\backup_original\pg_backup_render_ready_20261204_004541.sql"
   ```
4. **Update Super Admin Email (`ADM101`)** to your real email address (if not updated before backup):
   ```powershell
   & "C:\Users\Lenovo ThinkPad\local_postgres\pgsql\bin\psql.exe" "<YOUR_RENDER_EXTERNAL_DATABASE_URL>" -c "UPDATE users SET email = '<YOUR_REAL_ADMIN_EMAIL>' WHERE user_id = 'ADM101';"
   ```
5. Verify restored row counts match (`T101` + `T102` intact, zero duplicates):
   ```powershell
   & "C:\Users\Lenovo ThinkPad\local_postgres\pgsql\bin\psql.exe" "<YOUR_RENDER_EXTERNAL_DATABASE_URL>" -c "SELECT tenant_id, business_name FROM tenants ORDER BY tenant_id; SELECT COUNT(*) AS customers FROM customers; SELECT COUNT(*) AS bookings FROM bookings;"
   ```

---

## 7. How to Verify the Live Website and Test Registration

1. **Health Check:** Open `https://<your-render-url>.onrender.com/api/health` and confirm:
   ```json
   {"status": "ok", "database": "connected"}
   ```
2. **HTTPS & Landing Page:** Open `https://<your-render-url>.onrender.com/` (also test `http://` redirects automatically to `https://`). Confirm the Cherry Cola **TentFlow** landing page loads with zero console errors.
3. **Verify Existing Workspace (`T101`):**
   - Go to `/login` and sign in as Sharma Ji Tent House (`T101`).
   - Confirm your existing `T101` customer, inventory, booking, and payment records are intact.
   - Immediately use `/forgot-password` → `/reset-password` (or update password) to rotate the Owner and Super Admin passwords.
4. **Test Live Registration & SMTP Email Verification:**
   - Open `/register` and register a fresh test business using a real email address you control.
   - Confirm login is **blocked** before clicking the verification link (`Email verification required before first login`).
   - Open your email inbox, click the verification link (`/verify-email?token=...`), then log in and complete `/onboarding`.
5. **Test Password Reset & Tenant Isolation:**
   - Test `/forgot-password` on your new test account and verify the reset email arrives and updates the password cleanly.
   - Confirm the new test workspace sees **0** records from `Sharma Ji Tent House` (`T101`).
6. **Verify Super Admin Console:**
   - Log in at `/login` with your updated `ADM101` Super Admin credentials, confirm `/admin` shows registered workspaces and aggregate counts only, and verify no private customer details are exposed.
