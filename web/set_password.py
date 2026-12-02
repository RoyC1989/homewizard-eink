#!/usr/bin/python3
"""Sets the dashboard password: `sudo einkweb-password` on the Pi.

Every browser that is logged in has to log in again with the new password.
"""
import getpass
import grp
import os
import sys
from pathlib import Path

from auth import MIN_LENGTH, write_auth

PATH = Path(os.environ.get("EINKWEB_AUTH_PATH", "/etc/einkweb/auth.json"))


def main() -> int:
    if os.geteuid() != 0:
        print("Run as root: sudo einkweb-password", file=sys.stderr)
        return 1
    first = getpass.getpass("Nieuw dashboardwachtwoord: ")
    if len(first) < MIN_LENGTH:
        print(f"Minstens {MIN_LENGTH} tekens.", file=sys.stderr)
        return 1
    if getpass.getpass("Nog eens: ") != first:
        print("De twee wachtwoorden verschillen.", file=sys.stderr)
        return 1
    try:
        group_id = grp.getgrnam("einkweb").gr_gid
    except KeyError:
        print("Group einkweb is missing: deploy the dashboard first.", file=sys.stderr)
        return 1
    write_auth(PATH, first, group_id)
    print("Wachtwoord ingesteld; aangemelde browsers moeten opnieuw aanmelden.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
