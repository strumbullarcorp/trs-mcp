"""Reading a source tree for TRS: which files to send, which to skip, and the structure manifest.

Standard library only, so it runs on a developer's machine (the connector, ``trs index``) as well as inside
the TRS server. Files that usually hold secrets are never read into TRS: by name (``.env``,
``appsettings*.json``, keys and certificates, ...) and by content (private keys, cloud and API keys, connection strings
with a password). They are reported by path only, never by value.
"""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".idea", ".vscode", "target", ".mypy_cache",
             ".pytest_cache", ".tox", "coverage", ".next", "bin", "obj", ".vs"}
TEXT_EXTS = {".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".cs", ".go", ".rs", ".rb", ".php", ".c", ".h", ".cpp", ".hpp", ".kt", ".swift",
             ".scala", ".sql", ".sh", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".md", ".markdown", ".txt", ".json", ".html", ".htm", ".xml", ".csv",
             ".razor", ".cshtml"}
# Never sent to TRS, whatever their extension.
SECRET_FILE_PATTERNS = [".env", ".env.*", "*.env", "*.pem", "*.key", "*.pfx", "*.p12", "*.jks", "*.kdbx", "id_rsa*", "id_ed25519*", "id_ecdsa*",
                        "secrets.json", "*secrets*.json", "*.secrets.*", "appsettings*.json", "credentials*", "*credentials*.json",
                        "service-account*.json", "*.tfvars", ".npmrc", ".pypirc", ".netrc", "usersecrets*"]
SECRET_CONTENT_RE = re.compile("|".join([  # noqa: FLY002
    r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----",
    r"\bAKIA[0-9A-Z]{16}\b",                          # AWS access key id
    r"\bsk-ant-[A-Za-z0-9_\-]{20,}",                  # Anthropic
    r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{32,}",            # OpenAI-style
    r"\bgh[pousr]_[A-Za-z0-9]{36,}\b",                # GitHub tokens
    r"\bxox[abprs]-[A-Za-z0-9-]{10,}",                # Slack
    r"\bAIza[0-9A-Za-z_\-]{35}\b",                    # Google API key
    r"\b[rs]k_live_[0-9a-zA-Z]{20,}",                 # Stripe live keys
]))
# A connection string with a literal password: a secret unless the value is an obvious placeholder (YOUR_PASSWORD, xxxx).
CONN_PASSWORD_RE = re.compile(r"[;\"']\s*(?:[Pp]assword|PASSWORD|[Pp]wd|PWD)=([^;\"'\s{}<>$%]{4,})[;\"']")
PLACEHOLDER_RE = re.compile(r"(?:your|my)[_-].*|x+|\*+|\.{3,}|change-?me|password", re.IGNORECASE)
PLACEHOLDER_CAPS_RE = re.compile(r"[A-Z0-9_]*(?:PASSWORD|PASS|PWD|SECRET|CHANGE)[A-Z0-9_]*")  # YOUR_DB_PASSWORD, NTRIP_USER_PASSWORD
# Generated or vendored content that answers no question about the code, left out unless asked for.
DEFAULT_IGNORE = ["graphify-out", "*/wwwroot/lib/*", "wwwroot/lib/*", "*.min.js", "*.min.css", "*.map", "package-lock.json",
                  "yarn.lock", "pnpm-lock.yaml", "packages.lock.json", "*.lock"]
# A file over 20 KB with a line longer than this was made by a tool (minified script or style without ".min" in its name,
# an exported data or icon-font project, a base64 blob): it answers no question about the code and can cost more than the
# rest of the project to index (one 763 KB single-line JSON file in Healthchecks: 10,732 segments, D-057).
GENERATED_LINE = 5_000
JS_IMPORT_RE = re.compile(r"""(?:import\s+(?:[\w*{}\s,]+\s+from\s+)?|require\()\s*['"]([^'"]+)['"]""")
CS_USING_RE = re.compile(r"^\s*using\s+([A-Za-z_][\w.]*)\s*;", re.MULTILINE)


@dataclass
class RepoFile:
    rel: str          # path relative to the root, with forward slashes
    data: bytes

    @property
    def sha256(self) -> str:  # the same hash TRS stores as a document's content_hash
        return hashlib.sha256(self.data).hexdigest()


@dataclass
class RepoScan:
    root: Path
    name: str
    commit: str | None
    files: list[RepoFile] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)   # too large, binary or empty
    secrets: list[str] = field(default_factory=list)   # left out because they look like they hold secrets

    def location(self, rel: str) -> str:
        return f"repo://{self.name}/{rel}"

    @property
    def manifest_location(self) -> str:
        return f"repo://{self.name}/__structure__.md"


def matches(rel: str, patterns: list[str]) -> bool:
    parts = rel.split("/")
    for pat in patterns:
        pat = pat.rstrip("/")
        if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(parts[-1], pat) or any(fnmatch.fnmatch(p, pat) for p in parts[:-1]):
            return True
    return False


def gitignore_patterns(root: Path, filename: str = ".gitignore") -> list[str]:
    gi = root / filename
    if not gi.exists():
        return []
    return [line.strip() for line in gi.read_text(errors="ignore").splitlines() if line.strip() and not line.startswith(("#", "!"))]


def is_binary(data: bytes) -> bool:
    return b"\x00" in data[:8192]


def looks_secret(rel: str, data: bytes) -> bool:
    name = rel.rsplit("/", 1)[-1].lower()
    if any(fnmatch.fnmatch(name, pat) for pat in SECRET_FILE_PATTERNS):
        return True
    text = data.decode("utf-8", errors="ignore")
    if SECRET_CONTENT_RE.search(text):
        return True
    return any(not _placeholder(m.group(1)) for m in CONN_PASSWORD_RE.finditer(text))


def _placeholder(value: str) -> bool:
    return bool(PLACEHOLDER_RE.fullmatch(value) or PLACEHOLDER_CAPS_RE.fullmatch(value))


def git_commit(root: Path) -> str | None:
    if not (root / ".git").exists():
        return None
    try:
        return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, check=False).stdout.strip() or None
    except Exception:  # noqa: BLE001  (no git, or not a repository)
        return None


def looks_generated(data: bytes) -> bool:
    return len(data) > 20_000 and any(len(line) > GENERATED_LINE for line in data.splitlines())


def scan(root: str | Path, name: str | None = None, max_file_bytes: int = 1_000_000, exclude: list[str] | None = None) -> RepoScan:
    """Every text file under ``root`` that TRS should hold, in path order.

    Left out: ``.gitignore``, ``.trsignore`` and ``.nexusignore`` patterns (same syntax), ``exclude`` patterns (e.g. ``"App/wwwroot/data/*"``),
    generated or vendored content (``DEFAULT_IGNORE``, and files with lines longer than ``GENERATED_LINE``), build folders,
    binaries, large files and likely secrets.
    """
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError(f"not a directory: {root}")
    out = RepoScan(root=root, name=name or root.name, commit=git_commit(root))
    patterns = DEFAULT_IGNORE + gitignore_patterns(root) + gitignore_patterns(root, ".trsignore") + gitignore_patterns(root, ".nexusignore") + [e.replace("\\", "/") for e in exclude or []]
    for path in sorted(root.rglob("*")):
        rel_parts = path.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts[:-1]) or path.name in SKIP_DIRS or path.is_dir():
            continue
        rel = path.relative_to(root).as_posix()
        if matches(rel, patterns) or path.suffix.lower() not in TEXT_EXTS:
            continue
        try:
            data = path.read_bytes()
        except OSError:
            out.skipped.append(rel)
            continue
        if len(data) > max_file_bytes or is_binary(data) or not data.strip() or looks_generated(data):
            out.skipped.append(rel)
        elif looks_secret(rel, data):
            out.secrets.append(rel)
        else:
            out.files.append(RepoFile(rel, data))
    return out


# ------------------------------------------------------------------ structure manifest
def module_name(rel: str) -> str:
    p = rel.removesuffix(".py")
    p = p.removesuffix("/__init__")
    return p.replace("/", ".")


def python_structure(rel: str, text: str, known_modules: set[str] | None = None) -> list[str]:
    mod = module_name(rel)
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [f"{mod} could not be parsed as Python."]
    lines, imports = [], []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            lines.append(f"{mod} defines class {node.name} at line {node.lineno}" + (f" with methods {', '.join(methods[:20])}." if methods else "."))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lines.append(f"{mod} defines function {node.name} at line {node.lineno}.")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            base = node.module
            if node.level:  # relative import -> absolute within the repo
                pkg = mod.split(".")[: -node.level] if not rel.endswith("__init__.py") else mod.split(".")[: len(mod.split(".")) - node.level + 1]
                base = ".".join(pkg + [node.module])
            subs = [f"{base}.{a.name}" for a in node.names if known_modules and f"{base}.{a.name}" in known_modules]
            imports += subs or [base]
    for imp in sorted(set(imports)):
        lines.append(f"{mod} imports {imp}.")
    return lines


def js_structure(rel: str, text: str) -> list[str]:
    out = []
    for target in sorted(set(JS_IMPORT_RE.findall(text))):
        if target.startswith("."):
            target = str((Path(rel).parent / target).as_posix())
        out.append(f"{rel} imports {target}.")
    return out


def cs_structure(rel: str, text: str) -> list[str]:
    return [f"{rel} imports {ns}." for ns in sorted(set(CS_USING_RE.findall(text)))]


def structure_manifest(scan_result: RepoScan, all_init_files: set[str] | None = None) -> tuple[str, int]:
    """The manifest text and how many modules it describes."""
    structure: list[str] = []
    py: dict[str, str] = {}
    modules = 0
    for f in scan_result.files:
        text = f.data.decode("utf-8", errors="ignore")
        if f.rel.endswith(".py"):
            py[f.rel] = text
            modules += 1
        elif f.rel.endswith((".js", ".jsx", ".ts", ".tsx")):
            structure += js_structure(f.rel, text)
            modules += 1
        elif f.rel.endswith(".cs"):
            structure += cs_structure(f.rel, text)
            modules += 1
    inits = all_init_files if all_init_files is not None else {p.relative_to(scan_result.root).as_posix()
                                                                for p in scan_result.root.rglob("__init__.py")}
    known = {module_name(r) for r in py} | {module_name(r) for r in inits}
    for rel, text in sorted(py.items()):
        structure += python_structure(rel, text, known)
    head = f"# Repository structure: {scan_result.name}\n\n" + (f"Commit {scan_result.commit}.\n\n" if scan_result.commit else "")
    return head + "\n".join(f"- {line}" for line in (structure or ["No modules found."])), modules
