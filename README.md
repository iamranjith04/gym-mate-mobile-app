# Gym Mate

Gym Mate connects gym owners, trainers, and trainees through two Expo React Native apps and a FastAPI backend.

Both mobile apps use a shared dark violet design with role-specific dashboards, fitness photography and bottom navigation. Use **More** to reach secondary tools and account settings. On the trainee dashboard, select a day in the weekly strip to view that day's scheduled plans.

| Location | Purpose |
| --- | --- |
| `mobile/trainer/` | Gym registration, member management, and coaching |
| `mobile/trainee/` | Daily workout and diet, completion, and progress logs |
| `mobile/shared/` | Shared screens, components, and API client |
| `backend/` | FastAPI service and SQLite storage |
| `backend/tests/` | API workflow and role-access tests |

## Run locally

Use Python 3.9 or newer, Node.js 20.19 or newer, and npm. The mobile projects use [Expo SDK 54](https://docs.expo.dev/versions/v54.0.0/). Use a compatible Expo Go client or development build. Commands below use PowerShell and run from the repository root.

### API

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
.venv/Scripts/python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

FastAPI serves interactive documentation at [localhost:8000/docs](http://localhost:8000/docs). The service creates `gym-mate.sqlite3` in the working directory. Set `GYM_MATE_DB` before starting the API to use another database path.

### Security and production deployment

The API uses random bearer session tokens. Only their SHA-256 digests are stored in SQLite. Sessions expire after 24 hours or 12 hours of inactivity. Password changes and **Sign out all devices** revoke all sessions. Passwords use versioned scrypt hashes, and existing hashes are upgraded after successful login. The API rate-limits login and registration attempts using the SQLite database. Login limits are 10 attempts per account and 60 per IP within five minutes.

Existing independent accounts must accept a gym invitation before an owner can associate them with a gym. Job approvals also require the applicant to accept the offer. Invitations expire after seven days. Owners can still create new accounts directly using the password entered in the form. Give new users a secure way to change that password immediately.

Before exposing the API publicly

- Terminate TLS at a managed load balancer or reverse proxy. Keep Uvicorn on a private network and allow traffic only from the proxy. Configure trusted proxy addresses explicitly with Uvicorn's `--forwarded-allow-ips` so rate limits use the real client address. Never trust arbitrary forwarded headers.
- Set `EXPO_PUBLIC_API_URL` to the HTTPS API address when building the mobile apps. Release builds reject HTTP API URLs. Local development can continue using HTTP.
- Place `GYM_MATE_DB` on a private, encrypted persistent volume. Restrict the directory to the service account and protect backups with encryption and separate key management. New database files are created with mode 0600 where supported. Existing files and directories need their permissions checked separately. SQLite itself does not encrypt database contents.
- Keep the database and backups out of web-served directories. Test restoration regularly. Never seed a production database.
- Configure request-size limits, additional traffic controls, TLS security headers and monitoring at the proxy. Restrict access to API documentation if it is not intended to be public. Monitor the `security_events` table through restricted operational access and define a retention policy.
- Run the service under a dedicated unprivileged account, patch dependencies regularly, and use a single host with a local SQLite file. Load-test the password hashing and rate limits before launch. Shared network filesystems and multiple hosts require a different deployment design.
- Tokens currently live only in React memory. If persistent sign-in is added, use platform secure storage such as Expo SecureStore and clear it on logout. Do not store tokens in ordinary app storage or logs.

The API cannot configure TLS, disk encryption, backup policies, or an external firewall on its own. These require deployment configuration. This project does not yet include MFA or verified email recovery.

### Local demo data

For a development database only, run the following from the repository root before starting the API.

```sh
.venv/bin/python -m backend.seed_demo --database gym-mate.sqlite3
```

The seed adds fictional accounts and records without replacing existing accounts. Repeating it when all demo accounts exist makes no changes. If a partial seed exists, inspect it before retrying. Never run the seed against a production database.

For a second set of easy local test accounts, use `--simple`:

```sh
.venv/bin/python -m backend.seed_demo --simple --database gym-mate.sqlite3
```

These accounts use `gym12345` as their password. The main logins are `owner@gym.exm`, `trainer@gym.exm`, and `trainee@gym.exm`. Other demo roles use the same email prefixes listed below with `@gym.exm`.

All demo accounts use `GymMateDemo!2026`.

| Test role | Email |
| --- | --- |
| Gym owner | `owner@gymmate-demo.example` |
| Assigned trainer | `trainer@gymmate-demo.example` |
| Trainee with workout history | `trainee@gymmate-demo.example` |
| Second trainee | `trainee2@gymmate-demo.example` |
| Pending onboarding | `onboarding@gymmate-demo.example` |
| Independent trainee with membership request | `applicant@gymmate-demo.example` |
| Independent trainer with job application | `independent-trainer@gymmate-demo.example` |
| Second gym owner | `second-owner@gymmate-demo.example` |
| Second gym trainer | `second-trainer@gymmate-demo.example` |
| Second gym trainee | `second-trainee@gymmate-demo.example` |
| Former member | `departed@gymmate-demo.example` |

Use the Trainer app for owners and trainers, and the Trainee app for trainees. Search near Bengaluru with a radius of at least 5 km to find the demo gyms. The first owner has pending requests, a job listing, onboarding forms, memberships and a departure notification. The first trainer has assigned trainees and a plan template.

### Mobile apps

```powershell
npm.cmd install
npm.cmd run trainer
```

Start the second app in another terminal.

```powershell
npm.cmd run trainee
```

The Trainer and Trainee Metro servers use ports 8081 and 8082. Press `a` in either terminal for a running Android emulator or scan the corresponding QR code from a compatible device. The default API URL is `http://10.0.2.2:8000` on Android and `http://localhost:8000` on iOS. On a physical device, connect it to the same network as the API computer and set the computer's LAN address in each Expo terminal before starting the app.

```powershell
$env:EXPO_PUBLIC_API_URL = 'http://192.168.1.10:8000'
```

Use the local HTTP setup with test data. Use an HTTPS API and a managed onboarding process before collecting real member data.

## Try the workflow

1. Open Gym Mate Trainer and register a gym. This creates the owner account.
2. Trainers and trainees can create independent accounts from their corresponding apps. In the owner workspace, create optional onboarding forms and add members; existing unassociated accounts with the same role are attached instead of duplicated. Multiple forms can be assigned and ordered. A trainer assignment is optional.
3. Gym members complete assigned onboarding forms in order, can move back and forward, and resume saved answers after signing in again. Independent accounts can use the app without gym onboarding.
5. Sign in as the trainer. Open the assigned trainee, load a plan date, and save the workout, diet, or both.
6. Sign in as the trainee in Gym Mate Trainee. The daily plan starts on the device's local date. Mark completed items and log weight or a progress note.
7. In the Trainer app, refresh the trainee's history to see their completion and progress.

Gyms store a searchable address and map point. Trainees can find gyms by radius, facilities, and membership price; trainers can find open gym jobs by radius. Gym discovery offers list and map views, address search, and current-location selection. Address lookup uses OpenStreetMap Nominatim and displays attribution. Searches are cached and rate-limited by the API to respect the [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/).

Membership plans are managed by the gym and can be requested by trainees. Owners can edit or deactivate plans, members, onboarding forms, and gym details; archived and completed records and existing plan assignments are retained where needed for history. Archived onboarding forms can be restored for future members. Owners can publish trainer jobs and review job applications, membership requests, and gym departure notices. Trainers can manage private reusable templates and assigned schedules. Existing date-based prescribed workouts and diet plans remain supported.

Trainees can log actual workout sessions separately from prescribed plans. Sessions support weighted, bodyweight, and duration exercises, with different values per set, draft saving, edits, soft deletion, and per-exercise analytics. Trainers can read workout history only for trainees currently assigned to them. Users can leave a gym from **My Gym**; accounts, workout history, assigned plan snapshots, and membership records remain, and gym owners receive an in-app notice. Leaving ends the active membership association without issuing a refund.

The workout API uses `POST /workout-sessions`, `GET /workout-sessions`, `PUT /workout-sessions/{id}`, `DELETE /workout-sessions/{id}`, and `GET /workout-progress`. Trainees can create and modify only their own sessions. A trainer may read these endpoints with a `trainee_id` only while assigned to that trainee. `POST /me/leave-gym` ends a trainer or trainee association; owners read and mark departure notices through `/owner/notifications`.

For standalone Android builds, provide a restricted Google Maps API key through `GOOGLE_MAPS_API_KEY`. The key is added to the client application and should be restricted to the Android package name and signing certificate. Expo Go uses its own maps configuration. iOS uses the platform map provider.

## Database upgrade

The API initializes new tables at startup and upgrades existing tables in place. Existing gym accounts, credentials, sessions, plans, progress, forms, memberships, advertisements, and applications are retained. Existing assigned forms are copied into the ordered onboarding table. Historical membership purchases keep a snapshot of their plan details and price. Workout sessions, exercises, and set performance are stored separately from prescribed daily plans; deleting a session archives it from analytics. Leaving a gym detaches account relationships and marks active enrollment snapshots ended without deleting payment history. Membership advertisements from earlier versions are no longer shown as listings; membership plans remain available through gym discovery. The database path remains controlled by `GYM_MATE_DB`.

## Checks

```powershell
.venv/Scripts/python.exe -m unittest discover -s backend/tests -v
npm.cmd run build:trainer
npm.cmd run build:trainee
git diff --check
```

Unittest discovers `test_*.py` files under `backend/tests/`. The Expo build checks export Android and iOS JavaScript bundles. The repository currently has no separate lint command.
