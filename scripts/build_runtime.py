"""Feature 11: copy the backend into the AgentCore CLI project so it can be deployed.

    python scripts\\build_runtime.py --agent-dir agentcore_app\\AdvisorRuntime\\app\\Advisor

It replaces the scaffold's main.py with runtime/main.py, copies backend/, services/, catalog/, pricing/,
writes runtime.env (settings from .env WITHOUT the profile, password or local-only values) and adds our
dependencies to pyproject.toml. Run it again after every code change, then 'agentcore deploy'.
"""
import argparse
import os
import re
import shutil
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEPENDENCIES = ["bedrock-agentcore", "strands-agents>=1.0", "boto3>=1.35", "pydantic>=2.0", "python-dotenv>=1.0", "markdown>=3.5", "requests>=2.31"]
SKIP_KEYS = {"AWS_PROFILE", "REVIEWER_PASSWORD", "BACKEND_MODE", "AGENT_RUNTIME_ARN", "AUTO_RUN"}

ap = argparse.ArgumentParser()
ap.add_argument("--agent-dir", required=True, help="the app/<AgentName> folder created by 'agentcore create'")
args = ap.parse_args()
dest = os.path.abspath(args.agent_dir)
if not os.path.isdir(dest):
    sys.exit(f"Not found: {dest}\nRun 'agentcore create' first (Feature 11, step 11.3).")

shutil.copy(os.path.join(ROOT, "runtime", "main.py"), os.path.join(dest, "main.py"))
print("  main.py            <- runtime/main.py")
for folder, src in (("backend", "app/backend"), ("services", "app/services"), ("catalog", "catalog"), ("pricing", "pricing")):
    target = os.path.join(dest, folder)
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, src), target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    print(f"  {folder + '/':18} <- {src}/")

env_lines = []
for line in open(os.path.join(ROOT, ".env"), encoding="utf-8"):
    key = line.split("=", 1)[0].strip()
    if line.strip() and not line.lstrip().startswith("#") and key not in SKIP_KEYS:
        env_lines.append(line.rstrip("\n"))
open(os.path.join(dest, "runtime.env"), "w", encoding="utf-8").write("\n".join(env_lines) + "\n")
print(f"  runtime.env        <- .env ({len(env_lines)} settings; profile/password/local-only values removed)")

pyproject = os.path.join(dest, "pyproject.toml")


def find_dependencies_block(text: str) -> tuple[int, int] | None:
    """Start/end of 'dependencies = [ ... ]', respecting quotes (entries like "pkg[extra] >= 1.0" contain brackets)."""
    m = re.search(r"^dependencies\s*=\s*\[", text, re.M)
    if not m:
        return None
    i, depth, quote = m.end(), 1, None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return m.start(), i + 1
        i += 1
    return None


def base_name(dep: str) -> str:
    return re.split(r"[<>=!~\[ ;]", dep.strip(), maxsplit=1)[0].lower()


if os.path.exists(pyproject):
    text = open(pyproject, encoding="utf-8").read()
    span = find_dependencies_block(text)
    if span:
        block = text[span[0]:span[1]]
        existing = re.findall(r'"([^"]+)"|\'([^\']+)\'', block)
        existing = [a or b for a, b in existing]
        names = {base_name(d) for d in existing}
        merged = existing + [d for d in DEPENDENCIES if base_name(d) not in names]
        new_block = "dependencies = [\n" + "".join(f'    "{d}",\n' for d in merged) + "]"
        text = text[:span[0]] + new_block + text[span[1]:]
        try:
            import tomllib
            tomllib.loads(text)  # refuse to write a broken file
        except ImportError:
            pass
        except Exception as e:  # noqa: BLE001
            sys.exit(f"  !! merged pyproject.toml would be invalid ({e}); left unchanged. Send me the file.")
        open(pyproject, "w", encoding="utf-8").write(text)
        print(f"  pyproject.toml     dependencies: {', '.join(merged)}")
    else:
        print("  !! pyproject.toml has no 'dependencies = [...]' list — add these by hand:", ", ".join(DEPENDENCIES))
else:
    print("  !! pyproject.toml not found — add dependencies by hand:", ", ".join(DEPENDENCIES))
print("\nNext: cd into the AgentCore project folder and run 'agentcore deploy'.")
