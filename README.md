# Gym Mate

Gym Mate connects gym owners, trainers and trainees through two Expo apps and a FastAPI service.

| Location | Purpose |
| --- | --- |
| `backend/main.py` | API, SQLite migrations and existing gym workflows |
| `backend/extended.py` | Verified accounts, invitations, privacy, reporting and customer tools |
| `mobile/shared/GymMate.js` | Shared role-specific mobile UI |
| `mobile/trainer/` | Owner and trainer app, Metro port 8081 |
| `mobile/trainee/` | Trainee app, Metro port 8082 |
| `backend/tests/` | API workflow and security regression tests |

## Local setup

Use Python 3.10 or newer, Node.js 20.19 or newer and npm.

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm install
~~~

Configure a local mailbox before starting the API. This directory contains live verification and reset codes. Keep it private and delete its contents when finished.

~~~sh
export GYM_MATE_MAIL_DIR="$PWD/.local-mail"
export GYM_MATE_DB="$PWD/gym-mate.sqlite3"
.venv/bin/python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
~~~

On Windows, use `.venv\Scripts\python.exe`, set environment variables with `$env:NAME = 'value'`, and run npm with `npm.cmd` if needed.

Start each app in a separate terminal.

~~~sh
npm run trainer
npm run trainee
~~~

Use a compatible Expo Go client or a development build. For physical devices, set `EXPO_PUBLIC_API_URL` to the API computer's LAN address before starting Expo. Android emulators default to `http://10.0.2.2:8000` and iOS simulators to `http://localhost:8000`. Release builds require HTTPS. Rebuild native development clients after adding native packages. Standalone Android maps require a restricted `GOOGLE_MAPS_API_KEY`.

## Account and invitation workflow

1. Register a gym owner, trainer or trainee account in the appropriate app.
2. Open the newest `.eml` file in the local mailbox and paste its code into the app. Set a password of at least 12 characters.
3. Owners invite members by email and select onboarding forms, a trainer and an optional membership. New members use the invitation code to create an account. Existing members sign in and review the invitation on Home.
4. Members review privacy settings and complete assigned forms. Sharing starts disabled. Trainees can enable specific categories for their assigned trainer or share form answers with the owner.
5. Forgot password sends a short-lived, single-use reset code. Reset revokes existing sessions.

Existing databases are upgraded in place. Previously created accounts must use **Verify an existing account** on the sign-in screen and set a new password through their mailbox. Old sessions cannot access the API until verification. Back up the database before upgrading.

Codes expire after 30 minutes. Invitations expire after seven days. The database stores token digests. Do not share codes or local mailbox files. With a job key configured, email is queued for the worker. Without a job key, development sends email directly. Recovery responses remain generic.

## Privacy and coaching

The trainee controls sharing under **Privacy and sharing**. Workout and progress access is limited to the assigned trainer and requires a grant. Previous-gym or pre-gym records require an additional grant. Existing records without a recorded gym are treated as historical. Owners receive onboarding completion metadata unless the member explicitly shares form answers. Grants are revoked when a gym relationship ends or a trainer changes. Access and consent changes are recorded without health answers.

Users can export their own data and submit a password-confirmed deletion request in Settings. Deletion requests can be cancelled during the grace period. The worker anonymizes non-owner accounts after the configured delay. Owner requests require operator review. Establish a retention and deletion process before launch, including backups and legally retained records.

Owners can review membership activity, self-reported gym check-ins, renewals and trainer workload. Workout participation summaries require opt-in and at least five consenting participants. Membership changes and renewals are sent as offers for the trainee to accept. Requests and invitations preserve the quoted terms and reject changed terms. No payment is collected by the app.

Trainers can use the exercise library, assign dated programs and message assigned trainees. The trainee app provides workout drafts, progress charts, membership history, coaching messages and updates. Optional reminders are local device notifications at 6 pm. Weight preferences use kilograms or pounds, while the API stores kilograms.

## Production configuration

Configure SMTP on the API host using `GYM_MATE_SMTP_HOST`, `GYM_MATE_SMTP_PORT` (default 587), `GYM_MATE_MAIL_FROM` and, when required, `GYM_MATE_SMTP_USER` and `GYM_MATE_SMTP_PASSWORD`. The client uses STARTTLS with certificate verification. Store credentials in a secret manager. Do not set `GYM_MATE_MAIL_DIR` in production.

- Terminate HTTPS at a managed proxy, restrict direct API access and configure trusted forwarded IPs explicitly.
- Keep SQLite on a private encrypted local volume with encrypted backups and tested restoration. Run under a dedicated unprivileged account. Use a different database deployment design for multiple hosts.
- Restrict access to the database, security events, privacy audit and deletion requests. Define retention and incident response procedures.
- Configure proxy request limits, monitoring and alerting. Restrict API documentation as appropriate.
- Configure production `EXPO_PUBLIC_API_URL`, signing credentials and store builds. Test verification email delivery, local notifications, location permissions and secure storage on real devices.
- Review applicable privacy and health-data obligations for the launch market. Validate the consent wording and retention policy before collecting real health information.

The application does not configure infrastructure, email domain authentication, store signing, payment processing or account deletion operations for you.

## Demo data

For a fresh development database only, run the seed command before starting the API.

~~~sh
.venv/bin/python -m backend.seed_demo --database gym-mate.sqlite3
~~~

The seed uses a mocked local delivery step and fictional verified accounts with password `GymMateDemo!2026`. Use `--simple` for `@gym.exm` accounts with password `Gym12345Demo!`. Never seed production. Search near Bengaluru to discover the demo gyms.

## Checks

~~~sh
.venv/bin/python -m unittest discover -s backend/tests -v
npm run build:trainer
npm run build:trainee
git diff --check
~~~

The test client requires local socket-pair support. Expo exports JavaScript bundles for Android and iOS. Real-device testing and signed release builds remain separate checks.

## Container deployment

The Compose configuration runs one API, one background worker and an optional Caddy HTTPS proxy on a single host. SQLite uses the persistent `gym-data` volume. The API is bound to the host loopback address by default.

For local testing with Docker Engine and Compose v2

~~~sh
python3 scripts/configure.py
docker compose config --quiet
docker compose up --build -d --wait
docker compose ps
~~~

The configuration script creates a private `.env` with a random Fernet job key and refuses to overwrite an existing file. Development email is written to `/data/mail` inside the volume. To inspect filenames without exposing message contents

~~~sh
docker compose exec api ls /data/mail
~~~

Read the relevant message only on a trusted machine. Email codes and mailbox files are credentials. Remove development mail before using the volume for any other purpose.

For a server deployment, edit `.env` or inject equivalent secrets through your deployment system.

- Set `GYM_MATE_ENV=production`, clear `GYM_MATE_MAIL_DIR=` and set the SMTP host, sender and credentials. Production startup rejects a local mailbox or missing SMTP host.
- Set `GYM_MATE_PUBLIC_URL` to the HTTPS API origin. Set `GYM_MATE_DOMAIN` to your public DNS name and point DNS at the server. Allow ports 80 and 443 for Caddy certificate issuance. Keep port 8000 private.
- Use the HTTPS profile when Caddy is the public proxy. The default private network is `172.30.47.0/24` and Caddy uses `172.30.47.10`. If that subnet conflicts with your network, change both Compose addresses and `GYM_MATE_TRUSTED_PROXIES` together. For an external proxy, set its exact trusted address and configure HTTPS there.

~~~sh
docker compose --profile https up --build -d --wait
docker compose ps
docker compose logs --tail=100 api worker
~~~

Set `EXPO_PUBLIC_API_URL=https://your-domain.example` when building each mobile app. Configure `EXPO_PUBLIC_EAS_PROJECT_ID` for opt-in push updates and the appropriate native push credentials in EAS. Set `EXPO_ACCESS_TOKEN` on the server if Expo push security is enabled. Push requires a compatible native development or release build and real-device testing. Local reminders are separate. Restrict the Android maps key and configure store signing before release.

### Data and operations

- Mount the Docker volume on encrypted storage with restricted host access. The application encrypts queued job payloads and uses salted password hashes and token digests. SQLite health records themselves require encrypted underlying storage. Keep the job key stable across restarts and retain it securely with backups.
- The API and worker share a local SQLite database. Run a single host and avoid network filesystems or multiple API hosts. A multi-host deployment needs a database migration and distributed job infrastructure.
- Configure monitoring for readiness, disk space, worker restarts, failed jobs and owner deletion reviews. Inspect queue counts and retry a failed job after correcting the cause.

~~~sh
docker compose exec api python -m scripts.jobs_admin
docker compose exec api python -m scripts.jobs_admin --retry JOB_ID
~~~

- Back up with a separate `GYM_MATE_BACKUP_KEY` supplied securely to the backup process. The backup script uses SQLite's online backup API and encrypts the snapshot. Restore to a new file, validate it, stop services and replace the database only after taking a current backup. Copy encrypted backups and keys to separate protected storage and regularly rehearse restoration.

~~~sh
python scripts/database_backup.py backup /path/to/gym-mate.sqlite3 /secure/path/snapshot.enc
python scripts/database_backup.py restore /secure/path/snapshot.enc /secure/path/restored.sqlite3
~~~

- The worker processes non-owner deletion requests after `GYM_MATE_DELETION_GRACE_DAYS`. Owner requests move to `owner_review` for a documented operator decision. Establish procedures for legally retained financial records, audit records, backup expiration and owner/gym transfer before launch.
- The mobile workout log keeps failed drafts in device secure storage by account and date. Restore the local draft from the workout screen and save after reconnecting. Conflicting server revisions return an error and require review. Remove local copies from the same screen when no longer needed.

### Mobile dependency maintenance

The workspace uses patched `tar`, `postcss` and `image-size` versions. The npm postinstall script adapts Metro's image loader to the newer image-size API. Revisit this adapter when upgrading Expo or Metro. Run `npm ci`, both exports and `npm audit` after dependency changes. Remaining moderate advisories should be tracked with Expo upgrades.

### Gym photo storage

Owners can upload gym photos from **My gym**, publish them by saving the profile, and delete uploaded photos. The API validates images, strips metadata and serves resized JPEGs. Uploaded photos are public to anyone with their URL. Do not upload health records or private documents.

- Local storage is the default. Compose writes photos under `/data/media` in the persistent volume. Back up this directory alongside the database.
- For S3-compatible storage, set `GYM_MATE_STORAGE=s3`, `GYM_MATE_S3_BUCKET` and optionally `GYM_MATE_S3_REGION` and `GYM_MATE_S3_ENDPOINT`. Grant the service access to get, put and delete objects in a private bucket. Prefer an IAM role or inject credentials securely.
- The default S3 server-side encryption header is `AES256`. Set `GYM_MATE_S3_SSE=` only if the provider uses its own bucket encryption policy and does not support that header.
- Set `GYM_MATE_PUBLIC_URL=https://your-domain.example` to the externally reachable API origin in production. Keep the bucket private because the API serves the images.
- Changing storage mode does not migrate existing objects. Copy the existing keys to the new backend before switching. Configure proxy body limits to accept the 5 MB image upload encoded as JSON, and rate-limit public media requests.
