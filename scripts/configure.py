"""Create a private local Compose configuration with a new job encryption key."""
import base64
import os
from pathlib import Path

root = Path(__file__).resolve().parents[1]
template = (root / ".env.example").read_text()
key = base64.urlsafe_b64encode(os.urandom(32)).decode()
contents = template.replace("GYM_MATE_JOB_KEY=\n", f"GYM_MATE_JOB_KEY={key}\n")
fd = os.open(root / ".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as f:
    f.write(contents)
print("Created .env with a private job key. Review the settings before deployment.")
