from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path

import paramiko


DEFAULT_HOST = "8.134.210.87"
DEFAULT_USER = "root"
REMOTE_SCRIPT = "/opt/pdf-bookmark-web/add_pdf_bookmarks_from_toc.py"
REMOTE_PYTHON = "/opt/pdf-bookmark-web/.venv/bin/python"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync add_pdf_bookmarks_from_toc.py to the server.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=22)
    parser.add_argument("--user", default=DEFAULT_USER)
    parser.add_argument(
        "--local",
        default=str(Path(__file__).resolve().parents[2] / "add_pdf_bookmarks_from_toc.py"),
        help="Local add_pdf_bookmarks_from_toc.py path.",
    )
    parser.add_argument("--key", default=os.environ.get("ALIYUN_SSH_KEY"), help="SSH private key path.")
    return parser.parse_args()


def connect(args: argparse.Namespace) -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    if args.key:
        key_path = Path(args.key).expanduser()
        key = paramiko.RSAKey.from_private_key_file(str(key_path))
        client.connect(
            args.host,
            port=args.port,
            username=args.user,
            pkey=key,
            timeout=20,
            banner_timeout=20,
            auth_timeout=20,
            look_for_keys=False,
            allow_agent=False,
        )
        return client

    password = os.environ.get("ALIYUN_SSH_PASSWORD") or getpass.getpass("SSH password: ")
    client.connect(
        args.host,
        port=args.port,
        username=args.user,
        password=password,
        timeout=20,
        banner_timeout=20,
        auth_timeout=20,
        look_for_keys=False,
        allow_agent=False,
    )
    return client


def run_checked(client: paramiko.SSHClient, command: str) -> str:
    stdin, stdout, stderr = client.exec_command(command, timeout=120)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    rc = stdout.channel.recv_exit_status()
    if rc != 0:
        raise RuntimeError(f"Remote command failed with code {rc}\nSTDOUT:\n{out}\nSTDERR:\n{err}")
    return out


def main() -> int:
    args = parse_args()
    local_path = Path(args.local).expanduser().resolve()
    if not local_path.exists():
        raise SystemExit(f"Local file not found: {local_path}")
    if local_path.name != "add_pdf_bookmarks_from_toc.py":
        raise SystemExit("Local file must be named add_pdf_bookmarks_from_toc.py")

    client = connect(args)
    try:
        remote_tmp = REMOTE_SCRIPT + ".uploading"
        sftp = client.open_sftp()
        try:
            sftp.put(str(local_path), remote_tmp)
            sftp.chmod(remote_tmp, 0o644)
        finally:
            sftp.close()

        command = f"""
set -euo pipefail
{REMOTE_PYTHON} - <<'PY'
import py_compile
py_compile.compile({remote_tmp!r}, doraise=True)
PY
install -m 0644 -o root -g root {remote_tmp!r} {REMOTE_SCRIPT!r}
rm -f {remote_tmp!r}
sha256sum {REMOTE_SCRIPT!r}
"""
        print(run_checked(client, command).strip())
        print("Synced add_pdf_bookmarks_from_toc.py successfully.")
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
