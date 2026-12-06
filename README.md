# Gym Mate

Gym Mate connects gym owners, trainers, and trainees through two Expo React Native apps and a FastAPI backend.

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

Membership plans are managed by the gym and can be requested by trainees. Owners can edit or deactivate plans, members, onboarding forms, and gym details; archived and completed records and existing plan assignments are retained where needed for history. Owners can publish trainer jobs and review job applications or membership requests. Trainers can manage private reusable templates and assigned schedules. Each date still supports one legacy workout and diet plan and one progress entry. Sign-in lasts until app restart, sign-out, or server session expiry.

For standalone Android builds, provide a restricted Google Maps API key through `GOOGLE_MAPS_API_KEY`. The key is added to the client application and should be restricted to the Android package name and signing certificate. Expo Go uses its own maps configuration. iOS uses the platform map provider.

## Database upgrade

The API initializes new tables at startup and upgrades existing tables in place. Existing gym accounts, credentials, sessions, plans, progress, forms, memberships, advertisements, and applications are retained. Existing assigned forms are copied into the ordered onboarding table. Historical membership purchases keep a snapshot of their plan details and price. Membership advertisements from earlier versions are no longer shown as listings; membership plans remain available through gym discovery. The database path remains controlled by `GYM_MATE_DB`.

## Checks

```powershell
.venv/Scripts/python.exe -m unittest discover -s backend/tests -v
npm.cmd run build:trainer
npm.cmd run build:trainee
git diff --check
```

Unittest discovers `test_*.py` files under `backend/tests/`. The Expo build checks export Android and iOS JavaScript bundles. The repository currently has no separate lint command.
