"""Known self-arming entry points must stay inside the human ceremony."""
import ast
from pathlib import Path


def test_production_arming_calls_are_confined_to_the_human_ceremony():
    root = Path(__file__).resolve().parents[1]
    sources = [root / "app.py", root / "config.py", root / "runner.py", *sorted((root / "services").glob("*.py"))]
    violations = []
    for path in sources:
        relative = path.relative_to(root).as_posix()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                value = node.value
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if isinstance(value, ast.Constant) and value.value is True:
                    if any(isinstance(t, ast.Attribute) and t.attr == "LIVE" for t in targets):
                        violations.append((relative, node.lineno, "direct LIVE assignment"))
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name == "set_armed":
                value = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "armed"), None)
                disarm = isinstance(value, ast.Constant) and value.value is False
                if not disarm and relative != "app.py":
                    violations.append((relative, node.lineno, "non-human arm call"))
            if name == "update_config":
                for key in node.keywords:
                    if key.arg == "LIVE" and not (isinstance(key.value, ast.Constant) and key.value.value is False):
                        if relative != "services/ledger.py":
                            violations.append((relative, node.lineno, "arm outside kill switch"))
    assert not violations, violations
