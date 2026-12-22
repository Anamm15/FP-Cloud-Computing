"""Nginx configuration and the container-side commands used by the PaaS."""
import hashlib
import ipaddress
import re

CONFIG = "/etc/nginx/conf.d/default.conf"
LOCK = "/dev/shm/paas-lock"


def endpoint(replica):
    address = ipaddress.IPv4Address(replica["address"])
    port = int(replica["ports"][0]["host_port"])
    return f"{address}:{port}"


def render(replicas):
    backends = [(replica["name"], endpoint(replica)) for replica in replicas]
    lines = [
        "log_format paas_control '.';",
        "server {",
        "    listen 127.0.0.1:8081;",
        "    access_log /dev/shm/paas-control.log paas_control;",
        "    location = /requests { stub_status; }",
        '    location / { return 200 "@revision@"; }',
        "}",
    ]
    if backends:
        lines += ["upstream paas_backends {"]
        lines += [f"    server {address}; # {name}" for name, address in backends]
        lines += ["}", "map $upstream_addr $paas_replica {", '    default "";']
        lines += [f"    ~(^|[[:space:]]){address.replace('.', '[.]')}$ {name};"
                  for name, address in backends]
        lines += ["}"]
    lines += ["server {", "    listen 80;", "    location / {"]
    if backends:
        lines += [
            "        proxy_pass http://paas_backends;",
            "        proxy_connect_timeout 2s;",
            "        proxy_next_upstream error timeout http_502 http_503 http_504;",
            "        proxy_hide_header X-PaaS-Replica;",
            "        add_header X-PaaS-Replica $paas_replica always;",
        ]
    else:
        lines += ["        return 503;"]
    lines += ["    }", "}"]
    config = "\n".join(lines)
    revision = hashlib.sha256(config.encode()).hexdigest()
    return config.replace("@revision@", revision), revision


def active_names(config):
    return re.findall(r"^    server [0-9.]+:[0-9]+; # ([a-z0-9-]+)$", config, re.MULTILINE)


def boot_command():
    config, _ = render([])
    return ["sh", "-ec", BOOT, "paas-router", CONFIG, config]


BOOT = r'''
if [ ! -e /etc/nginx/conf.d/.paas-initialized ]; then
    printf '%s\n' "$2" >"$1"
    touch /etc/nginx/conf.d/.paas-initialized
fi
rm -f /dev/shm/paas-control.log
exec nginx -g 'daemon off;'
'''


# Keep the previous configuration on failure. Workers keep serving it while nginx -t runs.
INSTALL = r'''
conf="$1"
candidate=$(mktemp /etc/nginx/conf.d/.paas-new.XXXXXX)
previous=$(mktemp /etc/nginx/conf.d/.paas-old.XXXXXX)
trap 'rm -f "$candidate" "$previous"' EXIT
cp "$conf" "$previous"
printf '%s\n' "$2" >"$candidate"
mv "$candidate" "$conf"
if ! nginx -t || ! nginx -s reload; then
    mv "$previous" "$conf"
    exit 1
fi
'''

# The config file and running workers may differ after an interrupted reload.
STATUS = ["wget", "-q", "-T", "2", "-O", "-", "http://127.0.0.1:8081/"]
REQUESTS = [
    "sh", "-ec",
    # Detect a router restart even if its new counter has already overtaken the old one.
    'cat /proc/sys/kernel/random/boot_id; awk \'{print $22}\' /proc/1/stat; '
    'wget -q -T 2 -O - http://127.0.0.1:8081/requests',
]


def request_counter(output):
    lines = output.splitlines()
    if len(lines) == 6 and lines[3].split() == ["server", "accepts", "handled", "requests"]:
        counts = lines[4].split()
        if len(counts) == 3 and all(count.isdecimal() for count in counts):
            return (lines[0], lines[1]), int(counts[2])
    raise ValueError("router request counter unavailable; redeploy with the updated PaaS controller")


DRAINED = [
    "sh", "-ec",
    """ps -o args | awk '/^[[:space:]]*nginx: worker process is shutting down/ { busy=1 } END { exit busy }'""",
]
