"""Tenant-internal PostgreSQL storage for PaaS applications."""
import secrets

import router

IMAGE = "postgres:16-alpine"
DATABASE = "app"
ROLE = "app"
PASSWORD_ENV = "PAAS_DB_PASSWORD"
MEM_MB = 256


def spec(name, host):
    return {
        "name": name, "image": IMAGE, "host": host,
        "cpus": 0.5, "mem_mb": MEM_MB, "ports": [5432], "expose": "internal",
        "env": {
            "POSTGRES_DB": DATABASE, "POSTGRES_PASSWORD": secrets.token_hex(32),
            PASSWORD_ENV: secrets.token_hex(32),
        },
    }


def public_info(name, container):
    return {
        "storage": name, "engine": "postgresql", "container": container["name"],
        "host": container["host"], "state": container["state"],
    }


def database_url(container):
    password = container["env"][PASSWORD_ENV]
    return f"postgresql://{ROLE}:{password}@{router.endpoint(container)}/{DATABASE}"


# Connect over TCP to wait for the final PostgreSQL process. The temporary
# server started by docker-entrypoint during initialization only listens on a socket.
CHECK = [
    "sh", "-ec",
    'PGCONNECT_TIMEOUT=2 PGPASSWORD="$PAAS_DB_PASSWORD" '
    'psql -XAtq -h 127.0.0.1 -U app -d app -c "SELECT 1"',
]

BOOTSTRAP = [
    "sh", "-ec", r"""
pg_isready -q -h 127.0.0.1 -U postgres -d app
psql -Xq -v ON_ERROR_STOP=1 -U postgres -d app <<'SQL'
\getenv app_password PAAS_DB_PASSWORD
SELECT format('CREATE ROLE app LOGIN PASSWORD %L', :'app_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app')
\gexec
ALTER DATABASE app OWNER TO app;
SQL
""",
]
