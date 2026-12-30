"""Static import reachability and runtime call coverage.

Static reachability walks AST imports from environment/app/main.py.
Runtime coverage traces line execution while the entry probe and one
full recovery pass run, then reports which package modules executed
at least one line. Orphan modules are package files reachable by
neither measure.
"""

import ast
import collections
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "environment" / "app"


def module_files():
    return {path.stem: path for path in sorted(APP_DIR.glob("*.py"))}


def static_reachable():
    files = module_files()
    seen = set()
    stack = ["main"]
    while stack:
        name = stack.pop()
        if name in seen or name not in files:
            continue
        seen.add(name)
        tree = ast.parse(files[name].read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    targets = ["app." + alias.name for alias in node.names]
                    if node.module:
                        targets.append("app." + node.module)
                elif node.module:
                    targets = [node.module]
                    targets += [node.module + "." + alias.name
                                for alias in node.names]
            for target in targets:
                parts = target.split(".")
                if parts[0] == "app" and len(parts) > 1:
                    stack.append(parts[1])
                elif parts[0] == "app":
                    stack.append("__init__")
                elif parts[0] in files:
                    stack.append(parts[0])
    return seen


def runtime_executed():
    sys.path.insert(0, str(ROOT / "environment"))
    executed = collections.Counter()

    def tracer(frame, event, arg):
        if event == "line":
            filename = pathlib.Path(frame.f_code.co_filename)
            if filename.parent == APP_DIR:
                executed[filename.stem] += 1
        return tracer

    from app import main as entry
    from seed_live_rooms import generate_dataset
    sys.settrace(tracer)
    try:
        entry.probe()
        from app.service import recover_lecture_session
        recover_lecture_session(generate_dataset())
    finally:
        sys.settrace(None)
    return dict(executed)


def source_stats():
    files = module_files()
    total_bytes = 0
    lines = []
    for path in files.values():
        data = path.read_bytes()
        total_bytes += len(data)
        for line in data.decode("utf-8").splitlines():
            stripped = line.strip()
            if stripped:
                lines.append(stripped)
    counts = collections.Counter(lines)
    duplicate = sum(count - 1 for count in counts.values() if count > 1)
    rate = duplicate / len(lines) if lines else 0.0
    return {"src_files": len(files), "src_bytes": total_bytes,
            "src_lines": len(lines),
            "duplicate_line_rate": round(rate, 4)}


def duplicate_files():
    hashes = collections.defaultdict(list)
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        hashes[digest].append(str(path.relative_to(ROOT)))
    return [sorted(group) for group in hashes.values() if len(group) > 1]


def report():
    files = module_files()
    reachable = static_reachable()
    executed = runtime_executed()
    orphans = sorted(set(files) - reachable)
    unexecuted = sorted(set(files) - set(executed))
    stats = source_stats()
    stats.update({
        "modules": sorted(files),
        "static_reachable": sorted(reachable),
        "runtime_executed": sorted(executed),
        "orphan_modules": orphans,
        "orphan_count": len(orphans),
        "unexecuted_modules": unexecuted,
        "duplicate_files": duplicate_files(),
    })
    return stats


def main():
    data = report()
    print(json.dumps(data, indent=2, sort_keys=True))
    ok = (data["orphan_count"] == 0
          and not data["unexecuted_modules"]
          and data["src_files"] >= 14
          and data["src_bytes"] >= 55000
          and data["duplicate_line_rate"] <= 0.20
          and not data["duplicate_files"])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
