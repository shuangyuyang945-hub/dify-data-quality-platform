"""Prepare the pinned upstream deployment without exposing credentials."""
import argparse
import re
import secrets
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--platform-cidr", required=True, help="Only the quality platform Docker subnet")
args = parser.parse_args()
import ipaddress
ipaddress.ip_network(args.platform_cidr, strict=True)
root = Path(__file__).resolve().parents[1]
checkout = root / ".local" / "dify"
if not checkout.exists():
    subprocess.run(["git", "clone", "--depth", "1", "--branch", "1.18.0", "--filter=blob:none",
                    "--sparse", "https://github.com/langgenius/dify.git", str(checkout)], check=True)
    subprocess.run(["git", "-C", str(checkout), "sparse-checkout", "set", "docker"], check=True)
target = checkout / "docker" / ".env"
text = (checkout / "docker" / ".env.example").read_text(encoding="utf-8")
values = {
    "EXPOSE_NGINX_PORT": "127.0.0.1:18081", "EXPOSE_NGINX_SSL_PORT": "127.0.0.1:18443",
    "EXPOSE_PLUGIN_DAEMON_PORT": "127.0.0.1:15002", "EXPOSE_PLUGIN_DEBUGGING_PORT": "15003",
    "COMPOSE_PROFILES": "postgresql", "ENABLE_COLLABORATION_MODE": "false",
    "NGINX_SOCKET_IO_UPSTREAM": "api:5001", "VECTOR_STORE": "pgvector",
    "SSRF_PROXY_ALLOW_PRIVATE_IPS": args.platform_cidr,
    "SECRET_KEY": secrets.token_hex(32), "DB_PASSWORD": secrets.token_hex(24),
    "REDIS_PASSWORD": secrets.token_hex(24), "PLUGIN_DAEMON_KEY": secrets.token_hex(32),
    "PLUGIN_DIFY_INNER_API_KEY": secrets.token_hex(32), "DIFY_AGENT_API_TOKEN": secrets.token_hex(32),
    "DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN": secrets.token_hex(32),
    "CODE_EXECUTION_API_KEY": secrets.token_hex(32),
    "CONSOLE_API_URL": "http://localhost:18081", "CONSOLE_WEB_URL": "http://localhost:18081",
    "NEXT_PUBLIC_SOCKET_URL": "ws://localhost:18081", "LOG_LEVEL": "WARN",
}
values["SANDBOX_API_KEY"] = values["CODE_EXECUTION_API_KEY"]
values["CELERY_BROKER_URL"] = f"redis://:{values['REDIS_PASSWORD']}@redis:6379/1"
values["CELERY_WORKER_AMOUNT"] = "1"
values["SERVER_WORKER_AMOUNT"] = "1"
for key, value in values.items():
    if re.search(rf"^{key}=", text, re.M):
        text = re.sub(rf"^{key}=.*$", f"{key}={value}", text, flags=re.M)
    else:
        text += f"\n{key}={value}\n"
with target.open("x", encoding="utf-8") as output:
    output.write(text)
print("Prepared Dify 1.18.0 with random internal credentials and a narrow private network allowlist.")
