# 第二轮复现

从 memora-benchmarks 的 eval/evidence/budget/task/acceptance 目录执行。依赖与快照构造沿用[上一轮步骤](../reproduce.md)。本轮需要 Python 3.13、tiktoken 0.14.0、Git 和 Rust 工具链。不要关闭 Python 断言。先用已保存的表复核统计，无需联网或模型。

```sh
set -eu
export TASK_EVAL_ROUND=2
work=$(mktemp -d)
cp -R round2/results "$work/saved"
python -m unittest test_acceptance
(cd .. && python -m unittest test_stages)
python report.py "$work/saved"
python agent_report.py "$work/saved"
python citation_report.py "$work/saved"
diff -ru round2/results "$work/saved"
```

以下为完整重跑。MEMORA_SRC 是拥有两个产品提交的本地产品仓库。使用全新独立检出，httpx.sh 只在临时检出中附加测试，结束时核对并还原原文件。若使用已准备好的完整源码树，也可以直接将 work 指向包含 frozen、fresh 两个子目录的同一临时目录并跳过快照构造。新建快照会下载已校验的依赖包和三个开源仓库。

```sh
: "${MEMORA_SRC:?set MEMORA_SRC to the local product repository}"
export CARGO_TARGET_DIR="$work/target"
for rev in 48e3a9a8 6fdda551; do
  git -C "$MEMORA_SRC" worktree add --detach "$work/src-$rev" "$rev"
  (cd "$work/src-$rev" && cargo build --release --locked --bin memora)
  cp "$CARGO_TARGET_DIR/release/memora" "$work/bin-$rev"
done
bin="$work/bin-48e3a9a8"
final="$work/bin-6fdda551"
src="$work/src-6fdda551"
out="$work/output"
mkdir "$out" "$work/up"
python snapshots.py "$work/archives" "$work/frozen" --download
python freeze.py "$work/up" "$work/fresh" > "$work/generated.tsv"
cmp fresh.tsv "$work/generated.tsv"
python verify_facts.py "$work/fresh" > "$work/facts.tsv"
cmp results/facts.tsv "$work/facts.tsv"
sh round2/httpx.sh "$src" "$work/fresh" "$out/httpx.tsv"
python integrity.py "$final"
python chinese.py "$bin" "$work/frozen/ignore" "$out/chinese.tsv"
for arm in full base forms numbered previous links-guard boost; do
  python replay.py "$bin" "$work/fresh" "$arm" "$out/fresh-$arm.tsv" --fresh --trace --budgets 4096
  python replay.py "$bin" "$work/frozen" "$arm" "$out/frozen-$arm.tsv" --trace
done
python latency.py "$bin" "$work" "$out/timing.tsv"
python report.py "$out"
python chinese.py "$final" "$work/frozen/ignore" "$out/check-chinese.tsv"
cmp "$out/chinese.tsv" "$out/check-chinese.tsv"
python replay.py "$final" "$work/frozen" full "$out/check-frozen.tsv" --trace --budgets 4096
python replay.py "$final" "$work/fresh" full "$out/check-fresh.tsv" --trace --fresh --budgets 4096
```

真实 Agent 用 macOS sandbox-exec、OpenCode 1.18.30 和本机 18985 端口的 Qwen4-35B-A3B UD-Q4_K_M。按[上次的启动命令](../reproduce.md)准备同一 llama.cpp 构建和工具调用模板。运行时使用独立临时 HOME，禁用外网和其他工具。原始响应含源码，仅保存在本机。请为每个不同的二进制或配置使用独立目录。模型和延迟结果可能波动。

```sh
python agents.py "$bin" "$work/fresh" "$work/paired"
python grade.py "$work/paired" "$work/fresh" > "$out/agents.tsv"
python agent_report.py "$out"
python citation_report.py "$out"
python delivered_citations.py "$work/paired" "$out/delivered-citations.tsv"
python repeat_calls.py "$final" "$work/fresh" "$work/paired" > "$out/replayed.tsv"
python agent_report.py "$work/paired" "$work/coords.tsv"
python original.py "$final" "$work/frozen/ignore" "$work/short" 1024
cp "$work/short/original.tsv" "$out/original.tsv"
export FRESH_ROOT="$work/fresh" FRESH_CASES="$PWD/fresh.tsv" AGENT_COORDINATES="$work/coords.tsv"
test ! -e "$src/crates/code/tests/frozen_285_guard.rs"
cp guard.rs "$src/crates/code/tests/frozen_285_guard.rs"
(
  cd "$src"
  cargo test --release --locked -p memora-code --features local-model --test frozen_285_guard -- --nocapture
  mv crates/code/tests/frozen_285_guard.rs "$work/checked-guard.rs"
  cargo test --release --locked -p memora-code --features local-model
  cargo test --release --locked -p memora --test task_context
  cargo test --release --locked -p memora-runtime --lib task::
  cargo clippy --release --locked -p memora-code --all-targets --features local-model -- -D warnings
  cargo clippy --release --locked -p memora-runtime --lib --no-deps -- -D warnings
  export MEMORA_TASK_LINKS=1 MEMORA_TASK_COVERAGE=0 MEMORA_TASK_ABSTAIN=1
  export MEMORA_TASK_LOCAL_FORMS=1 MEMORA_TASK_LINE_NUMBERS=1
  python scripts/check_mcp.py "$final"
)
```

去掉 TASK_EVAL_ROUND 环境变量即可恢复前一轮的开关含义和 384 token 输出配置。第二轮正式 80 会话以外的短问探索表保留原运行的查询与回答，详情见报告。
