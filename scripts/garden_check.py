"""Run from any directory, using the project's Python when available."""
import ast
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def check():
    issues = []
    frontend = sorted((ROOT / "theater/src").rglob("*.ts"))
    frontend.extend(sorted((ROOT / "theater/tools").glob("*.mjs")))
    for path in frontend:
        body = path.read_text(encoding="utf-8-sig")
        if len(body.splitlines()) > 600:
            issues.append(f"{path.relative_to(ROOT)}: {len(body.splitlines())} > 600 lines")
        imports = re.finditer(r"""\b(?:from\s*|(?:import|require)\s*\(?\s*)["']([^"']+)["']""", body)
        for match in imports:
            if "cs2studio" in match[1].replace(chr(92), "/").split("/"):
                issues.append(f"{path.relative_to(ROOT)} depends on cs2studio")
    for path in [ROOT / "AGENTS.md", ROOT / "docs/charter.md", ROOT / "docs/HANDOFF.md",
                 *sorted((ROOT / "cs2studio").rglob("*.py"))]:
        body = path.read_text(encoding="utf-8-sig")
        limit = 600 if path.suffix == ".py" else 60
        if len(body.splitlines()) > limit:
            issues.append(f"{path.relative_to(ROOT)}: {len(body.splitlines())} > {limit} lines")
        if path.suffix != ".py":
            continue
        for node in ast.walk(ast.parse(body)):
            modules = []
            if isinstance(node, ast.Import):
                modules = [entry.name for entry in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [node.module or "", *(a.name for a in node.names)]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                modules = [node.value.replace(chr(92), "/").replace("/", ".")]
            if any("theater" in m.split(".") for m in modules):
                issues.append(f"{path.relative_to(ROOT)}:{node.lineno} depends on theater")
    return issues


if __name__ == "__main__":
    problems = check()
    for message in problems:
        print(message)
    local = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    temp = ROOT / "workspace_data/.tmp"
    temp.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=temp) as test_tmp:
        result = subprocess.run([str(local) if local.exists() else sys.executable, "-m", "pytest",
                                 "-q", "tests", "--basetemp", str(Path(test_tmp) / "pytest")],
                                cwd=ROOT, env={**os.environ, "TEMP": test_tmp, "TMP": test_tmp,
                                               "TMPDIR": test_tmp})
    if not (problems or result.returncode):
        print("Garden OK: document limits, source limits, ownership and core tests.")
    sys.exit(int(bool(problems or result.returncode)))
