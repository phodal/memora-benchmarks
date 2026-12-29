"""Create deterministic project-only snapshots and static, executable AST oracles."""

import ast
import collections
import csv
import io
import random
import subprocess
import sys
from pathlib import Path

PROJECTS = {
    "httpx": ("encode/httpx", "26d48e0634e6ee9cdc0533996db289ce4b430177", "httpx"),
    "jinja": (
        "pallets/jinja",
        "15206881c006c79667fe5154fe80c01c65410679",
        "src/jinja2",
    ),
    "marshmallow": (
        "marshmallow-code/marshmallow",
        "7a71dfcb7a57fd415c2adb9de8e123d2d5d2fda8",
        "src/marshmallow",
    ),
}
# Unsupported tasks include near-domain distractors. They concern this source snapshot only.
NEG = [
    (
        "Which Redis command persists HTTP connection statistics?",
        "持久化 HTTP 连接统计使用哪个 Redis 命令？",
    ),
    (
        "Where is Kafka retry topic retention configured?",
        "Kafka 重试主题保留时间在哪里配置？",
    ),
    (
        "Which SQLite table stores cached cookie jars?",
        "哪个 SQLite 表保存缓存的 Cookie 容器？",
    ),
    (
        "Where does the SSH transport negotiate a cipher?",
        "SSH 传输在哪里协商加密算法？",
    ),
    (
        "What is the default FTP passive port range?",
        "FTP 被动模式的默认端口范围是多少？",
    ),
    (
        "Which function performs automatic image watermarking?",
        "哪个函数自动添加图片水印？",
    ),
    ("How is a distributed lock renewed after a request?", "请求后如何续期分布式锁？"),
    (
        "Where is the MongoDB template collection opened?",
        "在哪里打开 MongoDB 模板集合？",
    ),
    (
        "Which S3 bucket is used by the native template loader?",
        "原生模板加载器使用哪个 S3 存储桶？",
    ),
    (
        "What SQL query deletes expired bytecode entries?",
        "用什么 SQL 查询删除过期字节码条目？",
    ),
    ("Which CSS minifier runs after rendering?", "渲染后运行哪个 CSS 压缩器？"),
    ("How many times does the SMTP delivery queue retry?", "SMTP 投递队列重试多少次？"),
    (
        "How are audio samples resampled before upload?",
        "上传前如何对音频样本重新采样？",
    ),
    ("Where is the payment gateway signature checked?", "在哪里检查支付网关签名？"),
    (
        "Which function pushes validation errors into Kafka?",
        "哪个函数把验证错误推送到 Kafka？",
    ),
    (
        "Where does the SQLite schema migration begin its transaction?",
        "SQLite 模式迁移在哪里开启事务？",
    ),
    (
        "Which LDAP server handles user authentication?",
        "哪个 LDAP 服务器负责用户认证？",
    ),
    (
        "Where are failed imports archived in Azure Blob Storage?",
        "导入失败后归档到 Azure Blob Storage 的哪里？",
    ),
    ("How is the DNS resolver cache invalidated?", "如何使 DNS 解析器缓存失效？"),
    (
        "Where does the task scheduler select a worker process?",
        "任务调度器在哪里选择工作进程？",
    ),
]


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], text=True).strip()


def snapshot(root, up, repo):
    url, rev, src = PROJECTS[repo]
    if not up.exists():
        subprocess.run(
            ["git", "clone", "--quiet", "https://github.com/" + url + ".git", up],
            check=True,
        )
    if not root.exists():
        root.mkdir(parents=True)
        for file in git(up, "ls-tree", "--name-only", "-r", rev, src).splitlines():
            if file.endswith(".py"):
                dst = root / file
                dst.parent.mkdir(exist_ok=True, parents=True)
                dst.write_bytes(
                    subprocess.check_output(["git", "-C", up, "show", rev + ":" + file])
                )
        git(root, "init", "-q")
        git(root, "add", "-f", ".")
        git(
            root,
            "-c",
            "user.name=Lab",
            "-c",
            "user.email=lab@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "Snapshot",
        )
    return git(root, "rev-parse", "HEAD^{tree}")


def questions(root):
    defs = collections.defaultdict(list)
    callers = []
    imports = {}
    defaults = []
    for f in sorted(root.rglob("*.py")):
        path = f.relative_to(root).as_posix()
        tree = ast.parse(f.read_text())
        imports[path] = {
            alias.asname or alias.name: (imp.module or "").split(".")[-1]
            for imp in ast.walk(tree)
            if isinstance(imp, ast.ImportFrom)
            for alias in imp.names
        }
        for cls in [tree] + [c for c in tree.body if isinstance(c, ast.ClassDef)]:
            for node in cls.body:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                name = (cls.name + "." if cls is not tree else "") + node.name
                callers.append((path, name, node))
                if cls is tree and node.args.args:
                    defs[node.name].append((path, node))
                for arg, val in zip(
                    reversed(node.args.args), reversed(node.args.defaults)
                ):
                    if (
                        isinstance(val, ast.Constant)
                        and type(val.value) in (bool, int, str)
                        and str(val.value).strip()
                        and str(val.value).strip() == str(val.value)
                        and len(str(val.value)) < 24
                    ):
                        defaults.append((path, name, node, arg, val))
    out = []
    for path, owner, node in callers:
        for call in ast.walk(node):
            if (
                not isinstance(call, ast.Call)
                or not call.args
                or not isinstance(call.args[0], (ast.Name, ast.Attribute))
            ):
                continue
            if not isinstance(call.func, (ast.Name, ast.Attribute)):
                continue
            fn = call.func.id if isinstance(call.func, ast.Name) else call.func.attr
            if len(defs[fn]) != 1 or len(fn) < 4 or not isinstance(call.func, ast.Name):
                continue
            dst, callee = defs[fn][0]
            if (
                imports[path].get(fn) != Path(dst).stem
                or call.lineno < node.lineno
                or dst == path
                or len(
                    [
                        c
                        for c in ast.walk(node)
                        if isinstance(c, ast.Call)
                        and isinstance(c.func, ast.Name)
                        and c.func.id == fn
                    ]
                )
                != 1
            ):
                continue
            param = callee.args.args[0]
            a = ast.unparse(call.args[0])
            if len(a) > 36:
                continue
            refs = [
                (path, node.lineno),
                (path, call.args[0].lineno),
                (dst, callee.lineno),
                (dst, param.lineno),
            ]
            out.append(
                (
                    "X",
                    f"In {owner}, what first argument is passed to {fn}, and which parameter receives it?",
                    f"{owner} 调用 {fn} 时传入的第一个实参是什么，接收它的形参叫什么？",
                    refs,
                    a,
                    param.arg,
                )
            )
    counts = collections.Counter(n.split(".")[-1] for _, n, _ in callers)
    for path, name, node, arg, val in defaults:
        kind = "D" if counts[node.name] > 1 else "S"
        out.append(
            (
                kind,
                f"What is the default value of {arg.arg} in {name} and which module defines it?",
                f"{name} 的 {arg.arg} 默认值是什么，定义在哪个模块？",
                [(path, node.lineno), (path, val.lineno)],
                str(val.value),
                Path(path).stem,
            )
        )
    return out


def generate(up, root):
    rows = []
    rng = random.Random(285)
    for i, repo in enumerate(PROJECTS):
        tree = snapshot(root / repo, up / repo, repo)
        cases = questions(root / repo)
        print(repo, collections.Counter(c[0] for c in cases), tree, file=sys.stderr)
        rng.shuffle(cases)
        seen = set()
        for kind, cap in [("X", 12), ("D", 5), ("S", 20), ("D", 20)]:
            for k, en, zh, refs, a, b in cases:
                if (
                    k != kind
                    or not cap
                    or len(seen) >= [21, 21, 18][i]
                    or refs[0] in seen
                ):
                    continue
                seen.add(refs[0])
                cap -= 1
                rows.append(
                    [
                        repo,
                        tree,
                        len(rows) + 1,
                        k,
                        en,
                        zh,
                        " ".join(dict.fromkeys(f"{f}:{n}" for f, n in refs)),
                        a,
                        b,
                    ]
                )
        assert len(seen) == [21, 21, 18][i]
        for en, zh in NEG[7 * i : 7 * i + 7]:
            rows.append([repo, tree, len(rows) + 1, "N", en, zh, "", "", ""])
    output = io.StringIO()
    w = csv.writer(output, delimiter="\t", lineterminator="\n")
    w.writerow(["repo", "tree", "id", "kind", "en", "zh", "refs", "a", "b"])
    w.writerows(rows)
    # Preserve terminal empty fields when editors trim trailing whitespace.
    sys.stdout.write(output.getvalue().replace("\t\n", '\t""\n'))


if __name__ == "__main__":
    generate(*map(Path, sys.argv[1:]))
