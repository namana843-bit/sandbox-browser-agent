"""Stand-in secret provider for the end-to-end login test.

Prints the public practice-site credential (practicetestautomation.com publishes it on
the page itself) for the name given as argv[1]. A real deployment points
SBAGENT_SECRET_CMD at a vault bridge instead.
"""
import json
import sys

DEMO = {"practice-login": {"username": "student", "password": "Password123"}}

name = sys.argv[1] if len(sys.argv) > 1 else ""
if name not in DEMO:
    print(json.dumps({"error": f"no secret named {name}"}), file=sys.stderr)
    raise SystemExit(1)
print(json.dumps(DEMO[name]))
