#!/usr/bin/env python3
"""A fake `htpasswd` that takes the password on stdin, as the role calls it.

Supports `-n -i -B -C <cost> <user>` (print a bcrypt line) and
`-v -i <file> <user>` (verify). The real tool needs httpd-tools.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ocp_bcrypt_compat as bcrypt_compat  # noqa: E402
import sys


def main():
    args = sys.argv[1:]
    password = sys.stdin.read().split("\n", 1)[0]
    if "-v" in args:
        path, user = args[args.index("-i") + 1 :][:2]
        for line in open(path, encoding="utf-8").read().splitlines():
            name, _, hashed = line.partition(":")
            if name == user:
                if bcrypt_compat.verify_password(password, hashed):
                    print("Password for user %s correct." % user)
                    return 0
                sys.stderr.write("password verification error\n")
                return 3
        sys.stderr.write("User %s not found\n" % user)
        return 6
    if "-n" in args and "-B" in args and "-i" in args:
        cost = int(args[args.index("-C") + 1])
        user = args[-1]
        print("%s:%s" % (user, bcrypt_compat.hash_password(password, cost)))
        return 0
    sys.stderr.write("stub: unsupported arguments\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
