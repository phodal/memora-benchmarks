"""Test the frozen facts against parsed Python signatures without running external code."""

import ast
import csv
import inspect
import re
import sys
from functools import cache
from pathlib import Path

from replay import HERE, check


@cache
def module(path):
    return ast.parse(path.read_text())


def definition(tree, name):
    for part in name.split("."):
        (tree,) = [
            element
            for element in tree.body
            if isinstance(
                element, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
            )
            and element.name == part
            and not any(
                ast.unparse(d) in ("overload", "typing.overload")
                for d in element.decorator_list
            )
        ]
    return tree


def verify(c, root):
    refs = [
        (path, int(n))
        for path, n in (item.rsplit(":", 1) for item in c["refs"].split())
    ]
    path = refs[0][0]
    source = module(root / path)
    if c["kind"] == "X":
        match = re.fullmatch(
            r"In ([\w.]+), what first argument is passed to (\w+), and which parameter receives it\?",
            c["en"],
        )
        owner, name = match.groups()
        node = definition(source, owner)
        (call,) = [
            n
            for n in ast.walk(node)
            if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id == name
        ]
        arg = call.args[0]
        dest = refs[-1][0]
        assert any(
            isinstance(n, ast.ImportFrom)
            and (n.module or "").split(".")[-1] == Path(dest).stem
            and any(a.name == name and a.asname in (None, name) for a in n.names)
            for n in ast.walk(source)
        )
        callee = definition(module(root / dest), name)
        params = callee.args.posonlyargs + callee.args.args
        sig = inspect.Signature(
            [
                inspect.Parameter(p.arg, inspect.Parameter.POSITIONAL_ONLY)
                for p in params
            ]
        )
        assert sig.bind_partial(ast.unparse(arg)).arguments == {c["b"]: c["a"]}
        expected = [
            (path, node.lineno),
            (path, arg.lineno),
            (dest, callee.lineno),
            (dest, params[0].lineno),
        ]
    else:
        match = re.fullmatch(
            r"What is the default value of (\w+) in ([\w.]+) and which module defines it\?",
            c["en"],
        )
        arg, owner = match.groups()
        node = definition(source, owner)
        params = node.args.posonlyargs + node.args.args
        index = [p.arg for p in params].index(arg) - len(params)
        default = node.args.defaults[index]
        assert str(ast.literal_eval(default)) == c["a"] and Path(path).stem == c["b"]
        expected = [(path, node.lineno), (path, default.lineno)]
    assert list(dict.fromkeys(expected)) == refs


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(["id", "repo", "kind", "check"])
    for case in check.read(HERE / "fresh.tsv"):
        if case["refs"]:
            verify(case, Path(sys.argv[1]) / case["repo"])
        writer.writerow(
            [
                case["id"],
                case["repo"],
                case["kind"],
                "signature"
                if case["kind"] == "X"
                else "default"
                if case["refs"]
                else "no_positive_oracle",
            ]
        )
