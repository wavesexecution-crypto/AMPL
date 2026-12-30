# Deploying the AMPL LMS

Runs on one AMPL server: the app (waitress), PostgreSQL 16 and Caddy for TLS. Only ports 80 and 443 are open; the database has no published port.

> The container files were written on a machine without a running Docker engine. `docker compose config` accepts them, but the images have not been built or started. Do the first run on a test server.

## Requirements

- Linux server, 2 CPUs, 4 GB RAM and 40 GB encrypted disk as a starting point. Measure with AMPL's real volume.
- Docker Engine with Compose 2.23.1 or later; `age` for backups.
- A DNS name pointing at the server, and a certificate (AMPL's own, or Let's Encrypt if the server is reachable from the internet).
- Internet access while building, to fetch images and Python packages.
- Correct server time (NTP).

## First start

1. Copy this folder to `/opt/ampl-lms`, then as root:

   ```
   cd /opt/ampl-lms
   cp .env.example .env          # set domain, TLS, entity, RBI layer, branch
   mkdir -p certs && mkdir -m 700 secrets
   for s in lms_secret db_admin_password db_app_password admin_password; do openssl rand -hex 32 > secrets/$s; done
   chmod 444 secrets/*           # the 700 folder keeps other host users out
   ```

2. For AMPL's own certificate, put `tls.crt` (full chain) and `tls.key` in `certs/`, owned by root.
3. Start and check:

   ```
   docker compose up -d --build
   docker compose ps             # db, app: healthy
   curl https://YOUR-DOMAIN/health
   ```

4. Sign in as `admin` with the value in `secrets/admin_password`, and store it in AMPL's password manager. It is used only when the database is empty. After that, empty the file: `: > secrets/admin_password`.
5. **Store `secrets/lms_secret` in the password manager.** Audit-trail checks depend on it. If it is lost or changed, the audit check fails.

Entity, layer and branch are also read on the first start only.

## Users

Sign in as `admin`, open the users screen and add one login per person, with a password of 12 or more characters. Give the maker and the approver separate logins: nobody can approve their own request. Five wrong passwords lock a login for 15 minutes. Disable leavers the same day.

## Backup

Create the key pair on a different machine: `age-keygen -o ampl-lms-backup.key`. Keep the private key off this server. Put the public key (`age1...`) in root's crontab:

```
30 1 * * * AGE_RECIPIENT=age1... /opt/ampl-lms/backup.sh >> /var/log/ampl-lms-backup.log 2>&1
```

Files go to `/var/backups/ampl-lms` and are kept 35 days (`BACKUP_DIR` and `KEEP_DAYS` change this). Copy them to a second location every day, and alert if a night is missed. Confirm the retention period with compliance.

## Restore test (monthly)

On a machine that holds the private key and has Docker:

```
AGE_IDENTITY=ampl-lms-backup.key ./restore-test.sh lms-DATE.dump.age
```

It restores into a throwaway container and checks the append-only rules and audit numbering. Compare the counts it prints with the live system.

## Real restore

On a new server, prepare `.env`, `certs` and `secrets` with the **original** `lms_secret`. Then, with an empty database volume:

```
docker compose up -d db          # wait for healthy
age -d -i ampl-lms-backup.key lms-DATE.dump.age | docker compose exec -T db pg_restore -U postgres --exit-on-error -d lms
docker compose up -d --build
```

Check in the app that the audit trail is intact and the trial balance agrees before users return.

## Upgrades

1. Run `backup.sh` and a restore test.
2. Copy in the new code, raise `LMS_VERSION` in `.env`, and run `docker compose up -d --build`.
3. To go back, restore the old code and `LMS_VERSION`, and run the same command.

The app creates tables only in an empty database. It has no automatic schema changes, so a release that changes tables must come with its own tested SQL. Rebuild monthly for security patches with `docker compose build --pull && docker compose pull db caddy && docker compose up -d`. Moving to PostgreSQL 17 needs a dump and restore.

## Using AMPL's own PostgreSQL server

Create a database owned by a normal role (`NOSUPERUSER NOCREATEDB NOCREATEROLE`). In `compose.yaml`, remove the `db` service and the app's `depends_on: db`, remove `internal: true` from the `data` network, and set `LMS_DATABASE_URL` with `sslmode=verify-full`. The app container also needs the CA certificate mounted. Set `BACKUP_DSN` for `backup.sh`.

## Before real data

- [ ] Independent security test done and findings fixed
- [ ] AMPL compliance sign-off: interest, penal charges, NPA and provisioning, key facts statement, RBI layer
- [ ] Written authorisation from AMPL to load real borrower data
- [ ] Results compared with AMPL's current system on a sample of loans
- [ ] App uses a non-superuser role: `docker compose exec db psql -U postgres -c '\du lms'` shows no Superuser. This role owns the tables, so it could still remove the append-only rules; restrict who can read its password
- [ ] End-to-end tests pass on PostgreSQL 16 for the exact release
- [ ] Restore test passed; `lms_secret` and the backup key are stored separately
- [ ] Disk encryption, firewall (only 80 and 443), named admin access, and log and disk alerts in place
- [ ] Trial data removed: start with an empty database volume
