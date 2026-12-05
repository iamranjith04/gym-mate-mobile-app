# Gym Mate

Gym Mate connects gym owners, trainers, and trainees through two Expo React Native apps and a FastAPI backend.

| Location | Purpose |
| --- | --- |
| `mobile/trainer/` | Gym registration, roster management, and coaching |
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
2. Add a trainer with a name, email, and password. Add a trainee with their details and select their trainer.
3. Sign in as the trainer. Open the assigned trainee, load a plan date, and save the workout, diet, or both.
4. Sign in as the trainee in Gym Mate Trainee. The daily plan starts on the device's local date. Mark completed items and log weight or a progress note.
5. In the Trainer app, refresh the trainee's history to see their completion and progress.

Owners set the initial sign-in credentials for the profiles they create. Each date supports one workout and diet plan and one progress entry. Sign-in lasts until app restart, sign-out, or server session expiry.

## Checks

```powershell
.venv/Scripts/python.exe -m unittest discover -s backend/tests -v
npm.cmd run build:trainer
npm.cmd run build:trainee
git diff --check
```

Unittest discovers `test_*.py` files under `backend/tests/`. The Expo build checks export Android and iOS JavaScript bundles. The repository currently has no separate lint command.
