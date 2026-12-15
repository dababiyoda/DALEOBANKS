"""Temporary compatibility import; no independent identity implementation.

Canonical source: uniimente-kernel adapters/bridge_identity.py (boundary
package >= 0.1.3). Isolated asymmetric sender identity layered on the SR-001
v2 transport: this organ signs with ITS OWN workload key, never a shared one.
Live enforcement at intake waits on workload-key provisioning, which is a
founder-gated custody/credential act and is not performed here.
"""
from adapters.bridge_identity import *  # noqa: F403
from adapters.bridge_identity import attach_identity, verify_isolated, expected_spiffe_id  # noqa: F401
