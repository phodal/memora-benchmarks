"""Stage the tracked Memora suites in a disposable checkout, without downloading anything."""

import argparse
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parent
PARTS = ("eval", "scripts", "crates", "examples", "src")
PATCH = ROOT / "rust-harness.patch"


def stage(tree):
    if tree == ROOT or not (tree / "crates/code/Cargo.toml").is_file():
        raise SystemExit("Expected a Memora checkout")
    files = subprocess.check_output(
        ["git", "ls-files", "-z", "--", *PARTS], cwd=ROOT
    ).decode().split("\0")
    files = [Path(name) for name in files if name]
    if not files or not (ROOT / "eval/README.md").is_file():
        raise SystemExit("Missing benchmark checkout")
    for name in files:
        dest = tree / name
        if dest.exists() or dest.is_symlink() or dest.resolve() != dest:
            raise SystemExit(f"Refusing to overwrite {dest}")
        if not (ROOT / name).is_file() or (ROOT / name).is_symlink():
            raise SystemExit(f"Missing regular benchmark file: {name}")
    subprocess.run(["git", "apply", "--check", PATCH], cwd=tree, check=True)
    for name in files:
        dest = tree / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest)
    subprocess.run(["git", "apply", PATCH], cwd=tree, check=True)
    print(f"Staged {len(files)} benchmark files and Rust test hooks in {tree}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("memora", type=Path, help="local Memora checkout")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--worktree", type=Path, help="new directory for a detached HEAD worktree")
    group.add_argument("--ci", action="store_true", help="stage in a clean disposable CI checkout")
    args = parser.parse_args()
    tree = args.memora.resolve()
    if args.worktree:
        dest = args.worktree.resolve()
        subprocess.run(["git", "worktree", "add", "--detach", dest, "HEAD"], cwd=tree, check=True)
        tree = dest
    elif subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"], cwd=tree):
        raise SystemExit("CI staging requires a clean checkout")
    stage(tree)


if __name__ == "__main__":
    main()
