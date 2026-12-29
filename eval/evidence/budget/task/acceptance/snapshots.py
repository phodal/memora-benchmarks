"""Create four pinned, single-commit local snapshots. Python 3.12+.
Pass a directory containing the four named archives. --download explicitly allows
downloading missing public packages. Only archives matching the recorded hashes are used.
"""

import argparse
import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

# archive, checksum, root, subtrees, author timestamp, git tree, git commit
DATA = [
    (
        "ignore-0.4.35.crate",
        "df0a7d5f105e76bda602bed0a44af048542d3c9af12ec35aaf16f106c6f34270",
        "ignore",
        ("src", "tests"),
        1798350449,
        "a73e86cf81ef5eef16713ccacaf15c1fcb1ebb6a",
        "3d6ab21f1e9d37cf5e3d321108b85725a0161686",
    ),
    (
        "semver-1.0.28.crate",
        "8a7852d02fc848982e0c167ef163aaff9cd91dc640ba85e263cb1ce46fae51cd",
        "semver",
        ("src",),
        1798351033,
        "0327a3ca1172b175670c11f781a2ed7c90e8efa1",
        "e684025253a3831cf711ba1fda920e45cf6686a4",
    ),
    (
        "base64-0.22.1.crate",
        "72b3254f16251a8381aa12e40e3c4d2f0199f8c6508fbecb9d91f575e0fbb8c6",
        "base64",
        ("src",),
        1798351048,
        "fc10d7aa1af519619cca7f081e7d8fb4c20a3d6b",
        "948c602bb6c2d8d1b0a2f0eefa6b0fa22da6f636",
    ),
    (
        "tinydb-4.8.2.tar.gz",
        "f7dfc39b8d7fda7a1ca62a8dbb449ffd340a117c1206b68c50b1a481fb95181d",
        "tiny",
        (),
        1798351059,
        "9b652b09fb1a19940470fa86f34910ae0b859cd9",
        "2e2d657f084aef1b7c58d6e5d30db8a10188a7d7",
    ),
]


def run(packages, out, download):
    out.mkdir(parents=True, exist_ok=False)
    for file, sha, name, keep, ts, tree, commit in DATA:
        path = packages / file
        if not path.is_file() and download:
            path.parent.mkdir(exist_ok=True, parents=True)
            url = (
                "https://files.pythonhosted.org/packages/source/t/tinydb/" + file
                if name == "tiny"
                else "https://static.crates.io/crates/" + name + "/" + file
            )
            with urllib.request.urlopen(url, timeout=40) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != sha:
                raise ValueError("Unexpected download " + file)
            with path.open("xb") as f:
                f.write(data)
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("Wrong SHA256 " + file)
        root = out / name
        root.mkdir()
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for item in tar:
                pieces = Path(item.name).parts[1:]
                if not item.isfile() or not pieces or (keep and pieces[0] not in keep):
                    continue
                dst = root.joinpath(*pieces)
                if not dst.resolve().is_relative_to(root.resolve()):
                    raise ValueError("Bad archive path")
                dst.parent.mkdir(exist_ok=True, parents=True)
                with tar.extractfile(item) as src, dst.open("xb") as target:
                    shutil.copyfileobj(src, target)
                dst.chmod(item.mode & 0o755)
        date = str(ts) + " +0800"
        who = "Research" if name == "ignore" else "Lab"
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(out),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_DATE": date,
            "GIT_AUTHOR_NAME": who,
            "GIT_COMMITTER_NAME": who,
            "GIT_AUTHOR_EMAIL": "sample@example.invalid",
            "GIT_COMMITTER_EMAIL": "sample@example.invalid",
        }

        def git(*args, root=root, env=env):
            return subprocess.check_output(
                ["git", *args], cwd=root, env=env, text=True
            ).strip()

        git("init", "-b", "main", "-q")
        git("add", ".")
        git("commit", "-qm", "ignore 0.4.35" if name == "ignore" else "snapshot")
        if (
            git("rev-parse", "HEAD^{tree}") != tree
            or git("rev-parse", "HEAD") != commit
        ):
            raise RuntimeError(name + " snapshot mismatch")
        print(name, tree, commit)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archives", type=Path)
    p.add_argument("output", type=Path, help="new directory")
    p.add_argument("--download", action="store_true")
    a = p.parse_args()
    run(a.archives.resolve(), a.output.resolve(), a.download)
