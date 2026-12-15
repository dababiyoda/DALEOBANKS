"""CI inventory of known side-effect paths, without exempting raw transports.

This detects accidental adapter bypass and new network SDKs, not hostile Python
code execution. Every new write adapter or remote transport needs a reviewed
scope boundary and an explicit inventory update.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WRITE_METHODS = {
    "create_tweet", "_publish_impl", "_execute_write", "send_dm", "like", "unlike",
    "repost", "retweet", "follow", "follow_user", "upload_media", "media_upload",
    "send_direct_message", "create_direct_message", "unfollow", "unfollow_user",
    "delete_tweet", "unretweet", "create_media_upload", "send_sms",
}

# (file, method, nested function path) -> reviewed purpose.
ALLOWED = {
    ("services/social_base.py", "_publish_impl", "publish"): "guarded preparation wrapper",
    ("services/multiplexer.py", "create_tweet", "_publish_impl"): "calls guarded X facade",
    ("runner.py", "like", "search_and_engage_job"): "refused without exact grant",
    ("runner.py", "repost", "search_and_engage_job"): "refused without exact grant",
    ("runner.py", "send_dm", "value_dm_job"): "refused without exact grant",
}
for method in ("create_tweet", "upload_media", "like", "unlike", "repost", "follow", "send_dm"):
    ALLOWED[("services/x_client.py", "_execute_write", method)] = "single final authority boundary"
for wrapper, raw in (
    ("create_tweet", "create_tweet"), ("upload_media", "media_upload"),
    ("like", "like"), ("unlike", "unlike"), ("repost", "retweet"),
    ("follow", "follow_user"), ("send_dm", "send_direct_message"),
    ("send_dm", "create_direct_message"),
):
    ALLOWED[("services/x_client.py", raw, wrapper + "/_call")] = "callback supplied to final authority boundary"

NETWORK_MODULES = {"tweepy", "openai", "httpx", "requests", "aiohttp", "urllib.request",
                   "http.client", "socket", "smtplib", "ftplib", "paramiko", "boto3",
                   "twilio", "mastodon", "linkedin"}
NETWORK_IMPORTS = {
    ("services/x_client.py", "tweepy"),
    ("services/llm_adapter.py", "openai"),
    ("services/llm_adapter.py", "httpx"),
    ("services/embeddings.py", "urllib.request"),
    ("services/model_settings.py", "urllib.request"),
    ("services/wealthmachine_client.py", "urllib.request"),
}


def source_files():
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if (rel.as_posix() == "conftest.py" or any(part.startswith(".") or part in
                {"tests", "node_modules", "client"} for part in rel.parts)):
            continue
        yield rel.as_posix(), ast.parse(path.read_text(encoding="utf-8"))


def call_sites(tree, filename):
    sites, stack = set(), []
    def visit(node):
        is_func = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if is_func:
            stack.append(node.name)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in WRITE_METHODS):
            sites.add((filename, node.func.attr, "/".join(stack) or "<module>"))
        for child in ast.iter_child_nodes(node):
            visit(child)
        if is_func:
            stack.pop()
    visit(tree)
    return sites


def test_every_write_call_including_raw_transport_is_accounted_for():
    sites = set().union(*(call_sites(tree, path) for path, tree in source_files()))
    assert not sites - set(ALLOWED), f"ungoverned write site: {sorted(sites - set(ALLOWED))}"
    assert not set(ALLOWED) - sites, f"stale write exception: {sorted(set(ALLOWED) - sites)}"


def test_private_raw_transport_cannot_escape_x_client():
    escapes = []
    for path, tree in source_files():
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in {"_transport", "_execute_write"}:
                if path != "services/x_client.py":
                    escapes.append((path, node.attr, node.lineno))
    assert not escapes, f"private transport escape: {escapes}"


def test_only_reviewed_modules_import_network_transports():
    imports = set()
    for path, tree in source_files():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
                names.extend((node.module or "") + "." + alias.name for alias in node.names)
            else:
                continue
            for name in names:
                for module in NETWORK_MODULES:
                    if name == module or name.startswith(module + "."):
                        imports.add((path, module))
    assert imports == NETWORK_IMPORTS, f"network inventory changed: {imports ^ NETWORK_IMPORTS}"


def test_final_authority_is_before_raw_callback_and_has_no_retry():
    tree = ast.parse((ROOT / "services/x_client.py").read_text())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_execute_write")
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    lines = {name: min(n.lineno for n in calls if n.func.id == name)
             for name in ("authorize_write", "prepared_authority", "func")}
    assert lines["authorize_write"] < lines["prepared_authority"] < lines["func"]
    reservation = next(n for n in ast.walk(fn) if isinstance(n, ast.With)
                       and any(isinstance(item.context_expr, ast.Call)
                               and isinstance(item.context_expr.func, ast.Name)
                               and item.context_expr.func.id == "prepared_authority" for item in n.items))
    assert any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "func"
               for n in ast.walk(reservation))
    assert not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                   and n.func.attr == "record" for n in ast.walk(reservation))
    assert not any(isinstance(n, (ast.For, ast.AsyncFor, ast.While)) for n in ast.walk(fn))
    assert not fn.decorator_list


def test_raw_writes_pin_one_transport_and_only_supply_the_callback_to_the_gate():
    from services.x_client import GOVERNED_WRITE_FAMILIES, RAW_WRITE_METHODS
    tree = ast.parse((ROOT / "services/x_client.py").read_text())
    functions = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)}
    for name in GOVERNED_WRITE_FAMILIES:
        fn = functions[name]
        gate = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "_execute_write"]
        assert len(gate) == 1
        kwargs = {kw.arg: kw.value for kw in gate[0].keywords}
        assert isinstance(kwargs["transport"], ast.Name) and kwargs["transport"].id == "transport"
        assert isinstance(kwargs["func"], ast.Name) and kwargs["func"].id == "_call"
        for call in [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                     and n.func.attr in RAW_WRITE_METHODS[name]]:
            assert isinstance(call.func.value, ast.Name) and call.func.value.id == "transport"
        assert not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_call"
                       for n in ast.walk(fn))


def test_only_x_is_a_live_platform_adapter():
    live = []
    for path, tree in source_files():
        for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
            for statement in cls.body:
                if (isinstance(statement, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id in {"supports_live", "authority_at_transport"}
                                for t in statement.targets)
                        and isinstance(statement.value, ast.Constant) and statement.value.value is True):
                    live.append((path, cls.name, statement.targets[0].id))
    assert set(live) == {("services/multiplexer.py", "_XAdapter", "supports_live"),
                         ("services/multiplexer.py", "_XAdapter", "authority_at_transport")}


def test_bypass_detector_rejects_new_raw_and_high_level_calls():
    injected = ast.parse("async def job(client):\n    client._transport.create_tweet(text='bypass')\n    await client.send_dm('id', 'bypass')\n")
    assert len(call_sites(injected, "services/unreviewed.py") - set(ALLOWED)) == 2
