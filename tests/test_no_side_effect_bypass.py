"""Bypass guard: every call to a platform write method is accounted for.

The first loop's publish path is mediated at one seam
(BaseSocialClient.publish → services/publish_authority.py). This test
reads the source, finds every call to a platform write method, and fails
on any call site not listed below. A new direct call — the classic way a
governed system quietly grows an ungoverned path — breaks the build until
it is either routed through a gate or consciously listed here with its
reason.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

WRITE_METHODS = {
    "create_tweet", "_publish_impl", "send_dm", "like", "unlike",
    "repost", "retweet", "follow", "follow_user", "upload_media",
}

# The transport module defines the raw writes; calls inside it are the
# transport talking to the platform SDK, not a new path.
TRANSPORT = {"services/x_client.py"}

# (file, method, enclosing function) -> why it is allowed.
ALLOWED = {
    ("services/social_base.py", "_publish_impl", "publish"):
        "the seam itself; reached only after publish_authority grants",
    ("services/multiplexer.py", "create_tweet", "_publish_impl"):
        "X adapter implementation; only reachable through the seam",
    ("services/multiplexer.py", "upload_media", "_publish_impl"):
        "media upload inside the gated X adapter",
    # Gated inside XClient._execute_write: a live call needs a
    # write.<family> grant for the exact tweet or user. The Kernel gate
    # (DALEOBANKS #73) replaces that check when adopted.
    ("runner.py", "like", "search_and_engage_job"): "gated in XClient (write.like grant)",
    ("runner.py", "repost", "search_and_engage_job"): "gated in XClient (write.repost grant)",
    ("runner.py", "send_dm", "value_dm_job"): "gated in XClient (write.send_dm grant)",
}


def _call_sites():
    sites = set()
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(("tests/", "node_modules/", "client/", ".")) or rel in TRANSPORT:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        stack = []

        def visit(node):
            is_func = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            if is_func:
                stack.append(node.name)
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in WRITE_METHODS):
                sites.add((rel, node.func.attr, stack[-1] if stack else "<module>"))
            for child in ast.iter_child_nodes(node):
                visit(child)
            if is_func:
                stack.pop()

        visit(tree)
    return sites


def test_every_platform_write_call_site_is_accounted_for():
    unexpected = _call_sites() - set(ALLOWED)
    assert not unexpected, (
        "platform write called outside the governed seam; route it through "
        f"a gate or list it in ALLOWED with its reason: {sorted(unexpected)}"
    )


def test_the_allowlist_has_no_stale_entries():
    stale = set(ALLOWED) - _call_sites()
    assert not stale, f"allowlisted call sites no longer exist; remove them: {sorted(stale)}"


def test_publish_seam_consults_authority_before_the_platform():
    source = (ROOT / "services/social_base.py").read_text(encoding="utf-8")
    assert source.index("authorize_publish(") < source.index("self._publish_impl(")


def test_every_x_write_endpoint_is_governed_or_inside_the_publish_seam():
    from services.x_client import GOVERNED_WRITE_FAMILIES
    tree = ast.parse((ROOT / "services/x_client.py").read_text(encoding="utf-8"))
    writes = set()
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name == "_execute_write":
            continue
        calls_write = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                          and n.func.attr == "_execute_write" for n in ast.walk(fn))
        if not calls_write:
            continue
        for n in ast.walk(fn):
            if (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "endpoint" for t in n.targets)
                    and isinstance(n.value, ast.Constant)):
                writes.add(n.value.value)
    inside_publish_seam = {"create_tweet", "upload_media"}
    assert writes - inside_publish_seam == set(GOVERNED_WRITE_FAMILIES)


# Every module allowed to open a network client, and why. A new module that
# imports one fails the build until it is routed through a gate or listed
# here with its reason: the side-effect inventory stays complete.
NETWORK_MODULES = {
    "services/x_client.py": "X transport; every write gated (publish seam or write.<family> grant)",
    "services/llm_adapter.py": "local model chat; loopback-only base URL enforced in model_settings",
    "services/model_settings.py": "loopback opener; refuses non-loopback URLs and redirects",
    "services/embeddings.py": "local embeddings via the loopback opener",
    "services/wealthmachine_client.py": "signed internal organ bridge; synthetic-localhost only",
    "services/operator_notifications.py": "SMS to the operator's own number only (OPERATOR_PHONE)",
    "conftest.py": "test harness: blocks sockets, opens none",
}
NETWORK_IMPORTS = ("urllib.request", "httpx", "requests", "aiohttp", "smtplib", "socket",
                   "tweepy", "http.client", "openai", "twilio", "websockets", "stripe")


def _network_importers():
    found = set()
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(("tests/", "node_modules/", "client/", ".")):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=rel)):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(n == m or n.startswith(m + ".") for n in names for m in NETWORK_IMPORTS):
                found.add(rel)
    return found


def test_every_network_client_import_is_inventoried():
    unexpected = _network_importers() - set(NETWORK_MODULES)
    assert not unexpected, (
        "new module opens a network client outside the side-effect inventory; "
        f"gate it or list it in NETWORK_MODULES with its reason: {sorted(unexpected)}"
    )
    stale = set(NETWORK_MODULES) - _network_importers()
    assert not stale, f"inventoried modules no longer open a network client: {sorted(stale)}"


def test_operator_sms_only_reaches_the_operator():
    source = (ROOT / "services/operator_notifications.py").read_text(encoding="utf-8")
    # The recipient is fixed by configuration, never by a caller argument.
    assert '"To": os.getenv("OPERATOR_PHONE", "")' in source
    tree = ast.parse(source)
    send = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "send_sms")
    assert [a.arg for a in send.args.args] == ["body"]
