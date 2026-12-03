<#
.SYNOPSIS
  Creates a Render-compatible SQL backup (--no-owner --no-privileges) and verifies restoration into an isolated DB,
  including checking zero schema conflicts with SQLAlchemy init_db().
#>
param(
    [string]$PgBin = "C:\Users\Lenovo ThinkPad\local_postgres\pgsql\bin",
    [string]$SourceDb = "sharmaji_tent_house",
    [string]$VerifyDb = "sharmaji_restore_verify",
    [string]$BackupDir = "..\backup_original"
)

$ErrorActionPreference = "Continue"
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupFile = Join-Path $BackupDir "pg_backup_render_ready_$timestamp.sql"

Write-Host "1. Creating Render-compatible pg_dump (--no-owner --no-privileges) of '$SourceDb' -> $backupFile"
& "$PgBin\pg_dump.exe" -U postgres -d $SourceDb --no-owner --no-privileges --clean --if-exists -f $backupFile
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed" }

$ownerMatches = Select-String -Path $backupFile -Pattern "OWNER TO|GRANT |REVOKE "
if ($ownerMatches) {
    throw "Backup still contains role-specific OWNER TO / GRANT / REVOKE statements!"
}
Write-Host "   Confirmed: 0 OWNER TO / GRANT / REVOKE statements (Render PostgreSQL compatible)."

Write-Host "2. Creating empty isolated verification database '$VerifyDb'"
& "$PgBin\dropdb.exe" -U postgres --if-exists $VerifyDb 2>$null
& "$PgBin\createdb.exe" -U postgres $VerifyDb
if ($LASTEXITCODE -ne 0) { throw "createdb failed" }

Write-Host "3. Restoring dump into empty '$VerifyDb' using ON_ERROR_STOP=1"
& "$PgBin\psql.exe" -U postgres -d $VerifyDb -v ON_ERROR_STOP=1 -f $backupFile 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "psql restore failed" }

Write-Host "4. Testing SQLAlchemy init_db() after restoration (verifying zero schema conflicts)"
$env:DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/$VerifyDb"
.\venv\Scripts\python.exe -c "from app.database import init_db; init_db(); print('init_db() after restore: OK')"
if ($LASTEXITCODE -ne 0) { throw "init_db() conflicted with restored database!" }

$countQuery = "SELECT tbl, cnt FROM (SELECT 'tenants' AS tbl, COUNT(*) AS cnt FROM tenants UNION ALL SELECT 'users', COUNT(*) FROM users UNION ALL SELECT 'customers', COUNT(*) FROM customers UNION ALL SELECT 'inventory', COUNT(*) FROM inventory UNION ALL SELECT 'equipment_units', COUNT(*) FROM equipment_units UNION ALL SELECT 'bookings', COUNT(*) FROM bookings UNION ALL SELECT 'booking_items', COUNT(*) FROM booking_items UNION ALL SELECT 'payments', COUNT(*) FROM payments UNION ALL SELECT 'returns', COUNT(*) FROM returns) q ORDER BY tbl;"

$srcCounts = (& "$PgBin\psql.exe" -U postgres -d $SourceDb -t -A -c $countQuery) -join "`n"
$dstCounts = (& "$PgBin\psql.exe" -U postgres -d $VerifyDb -t -A -c $countQuery) -join "`n"

Write-Host "5. Source vs Restored row counts:"
Write-Host $dstCounts

if ($srcCounts -ne $dstCounts) {
    throw "Restore parity mismatch!`nSource:`n$srcCounts`nRestored:`n$dstCounts"
}

Write-Host "6. Cleaning up temporary verification database '$VerifyDb'"
& "$PgBin\dropdb.exe" -U postgres $VerifyDb

Write-Host "RENDER-COMPATIBLE BACKUP & RESTORE TEST PASSED (100% parity). Saved at: $backupFile"
