# Gym Mate

Gym Mate is a mobile platform for managing gym memberships and coaching. Gym owners manage members, plans and payments, trainers assign workouts and diets, and trainees track progress and manage their memberships.

The project includes two Expo apps and a FastAPI backend with SQLite. The owner and trainer experience lives in the trainer app. Trainees use the separate trainee app.

## How to run locally

### 1. Install dependencies

Use Python 3.10 or newer, Node.js 20.19 or newer and npm. Run these commands from the repository root.

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
npm install
~~~

### 2. Start the backend

For local development, write verification emails to a private local mailbox.

~~~sh
export GYM_MATE_ENV=development
export GYM_MATE_MAIL_DIR="$PWD/.local-mail"
export GYM_MATE_DB="$PWD/gym-mate.sqlite3"
unset GYM_MATE_JOB_KEY
.venv/bin/python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
~~~

The API is available at http://localhost:8000 and its interactive documentation at http://localhost:8000/docs.

### 3. Start the mobile apps

Open two separate terminals at the repository root.

~~~sh
npm run trainer
~~~

~~~sh
npm run trainee
~~~

The trainer app uses Metro port 8081 and the trainee app uses 8082. Open each with a compatible Expo Go client or development build.

Android emulators use `http://10.0.2.2:8000` by default. iOS simulators use `http://localhost:8000`. For a physical device on the same network, set the API address before starting each Expo app.

~~~sh
export EXPO_PUBLIC_API_URL="http://YOUR_COMPUTER_LAN_IP:8000"
~~~

Release builds require HTTPS. Rebuild the development client when native dependencies change. Standalone Android maps require a restricted `GOOGLE_MAPS_API_KEY`.

On Windows, use `.venv\Scripts\python.exe`, set environment variables with `$env:NAME = 'value'`, and use `npm.cmd` if needed.

### 4. Verify your account

Register in the appropriate app. Development verification and reset messages are written as `.eml` files in `.local-mail/`.

~~~sh
ls -t .local-mail/*.eml | head
~~~

Open the newest message for your address locally and enter its code in the app. Codes expire after 30 minutes. These files contain credentials, so keep them private.

A registration response of HTTP 200 does not confirm inbox delivery. If `GYM_MATE_JOB_KEY` is configured, run `python -m backend.jobs` with the same environment and database as the API. For real email delivery, configure SMTP as described in [Production configuration](#production-configuration). Compose loads its own `.env` configuration.

## Features and roles

| Role | Main features |
| --- | --- |
| Owner | Manage gym profiles, trainers and trainees, onboarding forms, membership plans and offers, attendance, reports, announcements and payment reviews. |
| Trainer | View assigned trainees, build workout and diet plans, manage appointments and exchange coaching messages with consenting trainees. |
| Trainee | Join a gym, review offers, renew or change membership plans, view payment history, record workouts and progress, manage privacy and coaching messages. |
| Receptionist | View permitted member and attendance information according to owner-assigned permissions. |

Membership status badges show active, expired or scheduled access. The notification worker sends expiry reminders and queues expiry emails. Optional Razorpay Route checkout supports manual renewals and plan changes. Owners can request account linking and payment reviews with an authenticator. An authorized operator verifies account ownership and handles refunds through Razorpay. See [Membership payments](#membership-payments) for setup and live-release checks.

## Project structure

| Location | Purpose |
| --- | --- |
| `backend/main.py` | FastAPI routes, authentication, SQLite schema and gym workflows |
| `backend/extended.py` | Verified accounts, invitations, privacy, membership offers and reporting |
| `backend/payments.py` | Razorpay orders, verification, reconciliation and membership fulfillment |
| `backend/mfa.py` | Owner authenticator enrollment and login |
| `backend/jobs.py` | Email, notification and membership scheduling worker |
| `mobile/shared/GymMate.js` | Shared role-specific mobile UI |
| `mobile/trainer/` | Owner and trainer app |
| `mobile/trainee/` | Trainee app |
| `backend/tests/` | API workflow and security regression tests |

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

Owners can review membership activity, self-reported gym check-ins, renewals and trainer workload. Workout participation summaries require opt-in and at least five consenting participants. Membership changes and renewals can be sent as offers for the trainee to accept. Requests and invitations preserve quoted terms. Optional Razorpay Route checkout is described below.

Trainers can use the exercise library, assign dated programs and message assigned trainees. The trainee app provides workout drafts, progress charts, membership history, coaching messages and updates. Optional reminders are local device notifications at 6 pm. Weight preferences use kilograms or pounds, while the API stores kilograms.

## Production configuration

Configure SMTP on the API host using `GYM_MATE_SMTP_HOST`, `GYM_MATE_SMTP_PORT` (default 587), `GYM_MATE_MAIL_FROM` and, when required, `GYM_MATE_SMTP_USER` and `GYM_MATE_SMTP_PASSWORD`. The client uses STARTTLS with certificate verification. Store credentials in a secret manager. Do not set `GYM_MATE_MAIL_DIR` in production.

- Terminate HTTPS at a managed proxy, restrict direct API access and configure trusted forwarded IPs explicitly.
- Keep SQLite on a private encrypted local volume with encrypted backups and tested restoration. Run under a dedicated unprivileged account. Use a different database deployment design for multiple hosts.
- Restrict access to the database, security events, privacy audit and deletion requests. Define retention and incident response procedures.
- Configure proxy request limits, monitoring and alerting. Restrict API documentation as appropriate.
- Configure production `EXPO_PUBLIC_API_URL`, signing credentials and store builds. Test verification email delivery, local notifications, location permissions and secure storage on real devices.
- Review applicable privacy and health-data obligations for the launch market. Validate the consent wording and retention policy before collecting real health information.

The application does not configure infrastructure, email domain authentication, store signing, Razorpay merchant approval or account deletion operations for you.

## Membership payments

Online payments are disabled by default. The integration uses Razorpay Standard Checkout in the device browser and Route linked accounts for independent gyms. The app returns to the membership screen to check the server status. Manual renewals and plan changes are supported. Automatic debits are outside this release.

Paid plans require verified checkout when `GYM_MATE_PAYMENTS_ENABLED=1`. Existing linked gyms continue to require payment if collection is switched off. Free plans and legacy gyms with payments disabled retain their existing offer workflow. New plans start after the current access period. Dates use an exclusive end date and the deployment-wide `GYM_MATE_TIMEZONE`, defaulting to `Asia/Kolkata`.

### Sandbox setup

1. Create a separate staging deployment and database. Obtain Razorpay test keys and confirm Route access and the intended funds flow with Razorpay. Test credentials must never be used against production.
2. Run `python3 scripts/configure.py` for a new local configuration. It generates independent job, MFA and checkout keys. For an existing deployment, securely generate and configure `GYM_MATE_MFA_KEY` as a Fernet key and `GYM_MATE_CHECKOUT_SECRET` as a random secret of at least 32 characters. Preserve keys across restarts and backups.
3. Set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `GYM_MATE_PUBLIC_URL` to the public HTTPS API origin, and `GYM_MATE_PAYMENTS_ENABLED=1`. Keep `GYM_MATE_ALLOW_LIVE_PAYMENTS=0`. Configure SMTP and the job key for email delivery. Never commit or share secrets.
4. Configure the Razorpay webhook URL `https://YOUR_DOMAIN/webhooks/razorpay` with the same webhook secret. Subscribe to payment authorization/capture and refund events. Enable automatic capture in the provider settings. Allow the checkout domain as required by Razorpay. Use HTTPS and redact checkout URLs from proxy/access logs.
5. Start the API, notification worker, payment reconciliation worker and HTTPS proxy. Compose includes all three application services. For non-Compose deployments run `python -m backend.jobs` and `python -m backend.payment_worker` separately alongside the API.

### Connecting a gym

The owner opens **Payments**, enrolls an authenticator, signs in again and requests a connection. The request contains no bank details. An authorized operator independently verifies the gym owner and completes Razorpay Route onboarding and KYC through the provider-approved process. The operator must verify the linked account belongs to that gym before linking it. The application does not collect bank documents.

The following commands run inside the API container. Replace the example IDs and operator name with verified values. The product ID is the Route product configuration ID.

~~~sh
docker compose exec api python -m backend.payments list-links --gym-id 42
docker compose exec api python -m backend.payments link --gym-id 42 \
  --account-id acc_EXAMPLE --product-id acc_prd_EXAMPLE \
  --confirm-gym-name "Example Gym" --operator ops_user
~~~

The CLI checks the provider account and activated Route product. For a bank change, verify the request independently, disable the old mapping and resolve outstanding checkouts before replacing it. Pass `--expected-old-account-id` to `link` when replacing a mapping. The provider must verify the new settlement destination. The CLI cannot establish legal ownership by itself.

~~~sh
docker compose exec api python -m backend.payments disable --gym-id 42 --operator ops_user
~~~

### Payment operations

The backend creates an order with the gym's linked account and verifies the captured payment, amount, currency and Route transfer before granting access. Signed webhooks, checkout verification and the reconciliation worker share the same transactional fulfillment path. Interrupted or ambiguous orders remain pending for reconciliation. A late capture or changed membership goes to review. Payment capture and bank settlement are separate states.

Owners can request review with a fresh authenticator code. Refunds and transfer reversals are handled by authorized operators in Razorpay under the agreed refund policy. The app does not initiate refunds automatically. Review provider records before any refund, and confirm any required Route reversal. Partial refunds and disputes require manual review.

~~~sh
docker compose exec api python -m backend.payments list-review --gym-id 42
docker compose exec api python -m backend.payments close-review --gym-id 42 \
  --payment-id 105 --operator ops_user
~~~

For an unfulfilled payment that has been fully refunded, use `resolve-refund` with the payment ID and operator. For an already fulfilled period, first review the access consequences and add `--revoke-access`. The command verifies the full refund with Razorpay before revoking that period. Use `resolve-empty` with `--confirm-no-order` only after checking the provider for an unresolved order creation older than 30 minutes. All changes require `--operator`.

Lost owner authenticators require independent identity verification by an authorized operator. The recovery command revokes all owner sessions and forces re-enrollment.

~~~sh
docker compose exec api python -m backend.mfa --user-id 123 --verified-identity
~~~

### Release checks

Run `.venv/bin/python -m unittest discover -s backend/tests -p test_payments.py -v` for simulated payment security tests. Test actual Razorpay sandbox payments, delayed and duplicate webhooks, UPI and card flows on devices, settlements, refunds and email delivery in staging. Monitor the payment worker, failed jobs, pending reviews and provider settlement reports. Protect the database and backups with encryption and restricted access.

Live collection requires a separate production database, live keys, provider approval and `GYM_MATE_ALLOW_LIVE_PAYMENTS=1`. Complete independent security review, verify HTTPS and operational recovery, and confirm tax, privacy and PCI obligations before enabling it. Shared sandbox credentials must never be used in production.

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
