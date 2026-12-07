"""Create fresh local secrets; refuse to overwrite an existing environment."""
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
password = secrets.token_hex(24)
values = {
    "POSTGRES_PASSWORD": password,
    "DATABASE_URL": f"postgresql+psycopg://quality:{password}@127.0.0.1:15432/quality",
    "API_KEY": secrets.token_hex(32),
    "S3_ACCESS_KEY": secrets.token_hex(12),
    "S3_SECRET_KEY": secrets.token_hex(32),
}
template = (root / ".env.example").read_text(encoding="utf-8")
for key, value in values.items():
    template = template.replace(f"{key}=\n", f"{key}={value}\n")
with (root / ".env").open("x", encoding="utf-8") as output:
    output.write(template)
(root / ".local" / "shared").mkdir(parents=True, exist_ok=True)
print("Created .env with random local credentials. Values are not printed.")
