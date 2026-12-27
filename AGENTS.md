# Repository Guide

## Project structure

- `backend/main.py` contains the FastAPI application, SQLite schema, authentication, role checks, and API routes.
- `backend/tests/test_workflow.py` covers the owner, trainer, and trainee API workflow and gym access boundaries.
- `mobile/shared/GymMate.js` contains the shared React Native UI, API client, and role-specific flows.
- `mobile/trainer/` and `mobile/trainee/` are separate Expo apps. Each has its own entry point, app config, and Metro port.
- The root `package.json` defines npm workspaces and convenience scripts for both apps.

## Development commands

Run from the repository root unless noted.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

```sh
npm install
npm run trainer
npm run trainee
npm run build:trainer
npm run build:trainee
.venv/bin/python -m unittest discover -s backend/tests -v
```

The trainer and trainee Metro servers use ports 8081 and 8082. On Windows, use `.venv\\Scripts\\python.exe` and `npm.cmd` as documented in `README.md`.

## Implementation notes

- Keep the Trainer and Trainee experiences in the shared `GymMate` component; select app-specific behavior through its `variant` prop.
- The backend is the authority for role and gym access. Preserve authorization checks in routes and validate cross-gym references before writes.
- SQLite is initialized by the FastAPI lifespan handler. `GYM_MATE_DB` selects the database file; the default is `gym-mate.sqlite3` in the current working directory.
- The API stores passwords as salted scrypt hashes and stores only digests of session tokens. Preserve those properties when changing authentication.
- Require account-holder consent for existing-account gym invitations and job offers. Revalidate gym and role relationships before accepting.
- Preserve authentication throttling, session expiry and revocation. Add regression tests for unauthorized access and replayed invitations.
- Keep credentials, session tokens and health answers out of security logs. Follow the production deployment guidance in `README.md` for HTTPS and encrypted database storage.
- Keep date handling in API paths ISO-formatted (`YYYY-MM-DD`). The mobile UI defaults to the device's local date.
- Shared UI colors, layout, and reusable controls are defined near the top and bottom of `mobile/shared/GymMate.js`.
- Follow the existing lightweight setup: the repository has no dedicated lint command or separate TypeScript build.

## Repository hygiene

- Do not commit generated `node_modules/`, Expo output, virtual environments, local databases, or `.env` files; these are ignored by `.gitignore`.
- Update `README.md` when setup commands, app behavior, or the documented workflow changes.

Additional rules

- Ask before pushing changes to remote main branch