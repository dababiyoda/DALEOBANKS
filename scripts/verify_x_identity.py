"""Read-only X identity check for EXPERIMENT-001 credential onboarding.

Run it on the machine that will run DALEOBANKS, after the founder has put the
X credentials into that machine's secret store or environment (X_API_KEY,
X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET, X_BEARER_TOKEN). Never paste
them into chat, a ticket or a repository file.

It makes one read call (get_me through the inventoried XClient), prints the
numeric account ID the credentials belong to, and exits. It refuses to run
armed, never prints a secret, and has no path to any write.
"""
from __future__ import annotations

import sys

NAMES = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET", "X_BEARER_TOKEN")


def main() -> int:
    from config import get_config

    config = get_config()
    if config.LIVE is not False:
        print("refused: the organ is armed; run this only while disarmed", file=sys.stderr)
        return 2
    missing = [name for name in NAMES if not getattr(config, name, "")]
    if missing:
        print(f"credentials not configured on this machine: {', '.join(missing)}", file=sys.stderr)
        return 1

    from services.x_client import XClient

    client = XClient()  # construction performs the single get_me read
    if not client.self_id:
        print("credentials did not authenticate (no account returned)", file=sys.stderr)
        return 1
    print(f"authenticated X account id: {client.self_id}")
    print("compare it with the account you intend to designate for EXPERIMENT-001;")
    print("record it in the decision, not the credentials.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
