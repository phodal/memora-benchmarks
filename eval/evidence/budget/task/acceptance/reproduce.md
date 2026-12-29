# #285 复核步骤

本次使用 Apple M4 Max、macOS 27.3、Rust 1.100.1、Python 3.13.7、tiktoken 0.14.0 和 OpenCode 1.18.30。脚本需要 Git、可用的 cl100k_base 缓存及未禁用的 Python 断言。先在当前 acceptance 目录复核已存结果，无须模型和外部源码。

```sh
set -eu
python -m unittest test_acceptance
(cd .. && python -m unittest test_stages)
work=$(mktemp -d)
cp -R results "$work/saved"
python report.py "$work/saved"
python agent_report.py "$work/saved"
diff -ru results "$work/saved"
```

## 构建与固定题集

在隔离的产品检出中测试。将 MEMORA_SRC 设为包含本次提交的产品仓库的绝对路径。主实验使用 443b29e8，最终版本 90ee5a7e 仅将一处 filter_map 拆成 filter 与 map。原版对照使用 0bbd8968。产品源码与题库分别保存在 memora、memora-benchmarks。

```sh
: "${MEMORA_SRC:?set MEMORA_SRC to the Memora checkout}"
export CARGO_TARGET_DIR="$work/target"
build_revision() {
  git -C "$MEMORA_SRC" worktree add --detach "$work/src-$1" "$1"
  (cd "$work/src-$1" && cargo build --release --locked --bin memora)
  cp "$CARGO_TARGET_DIR/release/memora" "$work/bin-$1"
}
build_revision 443b29e8
build_revision 90ee5a7e
bin="$work/bin-443b29e8"
final="$work/bin-90ee5a7e"
source_dir="$work/src-90ee5a7e"
out="$work/runs"
mkdir "$out" "$work/up"
python snapshots.py "$work/archives" "$work/frozen" --download
python freeze.py "$work/up" "$work/fresh" > "$work/generated.tsv"
cmp fresh.tsv "$work/generated.tsv"
python verify_facts.py "$work/fresh" > "$out/facts.tsv"
```

已有离线归档时省去 --download，并传入存放四个包的目录。freeze.py 会在上游检出不存在时克隆三个公开仓库。它核对固定提交的源码，使用单提交的项目 Python 文件树，排除测试和依赖。新快照固定 Git tree，另建时提交时间可能不同。逐题计算标签只发生在离线端。

## 检索与延迟

各组使用独立的临时数据库和真实 stdio MCP。脚本先清除继承的 MEMORA_ 环境开关，再显式传入三位配置。预算变体在同一题间轮转。重跑请用新的空输出目录，以免混入旧数据。

```sh
for arm in full links coverage both base links-guard; do
  exe="$bin"
  if [ "$arm" = links-guard ]; then exe="$final"; fi
  python replay.py "$exe" "$work/frozen" "$arm" "$out/frozen-$arm.tsv" --trace
  python replay.py "$exe" "$work/fresh" "$arm" "$out/fresh-$arm.tsv" --trace --fresh --budgets 4096
done
python latency.py "$bin" "$work" "$out/timing.tsv"
python report.py "$out"
python integrity.py "$final"
python replay.py "$final" "$work/frozen" full "$work/confirm-frozen.tsv" --trace --budgets 4096
python replay.py "$final" "$work/fresh" full "$work/confirm-fresh.tsv" --trace --fresh --budgets 4096
```

计时不含模型、进程启动或索引预热。每块启动一个 MCP，先发 Describe source layout，再计每次完整 tools/call 的往返。每仓选择 ABBA 或 BAAB，第二轮倒序。P95 使用最邻近上秩。质量表含诊断开销，不用其时间判定延迟门槛。

## 真实 Agent

在本机准备相同 GGUF 分片、工具模板和 llama.cpp b12973，设置 MODEL_DIR 后在单独终端启动。模型仅监听本机地址。

```sh
cd "$MODEL_DIR"
./llama-b12973/llama-server \
  --model Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf --alias Qwen4-35B-A3B \
  --host 127.0.0.1 --port 18985 --ctx-size 32768 --parallel 1 --n-gpu-layers 99 \
  -ub 128 -b 512 --jinja --chat-template-file qwen4-tool-reference.jinja
```

回到 acceptance 目录和原终端。OpenCode 使用 macOS sandbox-exec 限制外网。原始响应包含源码，保存在本机临时目录。中断后只补跑同一配置下缺失的编号。切换构建、模板或模型必须换目录。模型输出和延迟可能波动。

```sh
python agents.py "$bin" "$work/fresh" "$work/sessions"
python grade.py "$work/sessions" "$work/fresh" > "$out/agents.tsv"
python agent_report.py "$out"
python repeat_calls.py "$final" "$work/fresh" "$work/sessions" > "$out/replayed.tsv"
python agent_report.py "$work/sessions" "$work/coords.tsv"
export FRESH_ROOT="$work/fresh" FRESH_CASES="$PWD/fresh.tsv" AGENT_COORDINATES="$work/coords.tsv"
test ! -e "$source_dir/crates/code/tests/frozen_285_guard.rs"
cp guard.rs "$source_dir/crates/code/tests/frozen_285_guard.rs"
(
  cd "$source_dir"
  cargo test --release --locked -p memora-code --features local-model --test frozen_285_guard -- --nocapture
  mv crates/code/tests/frozen_285_guard.rs "$work/checked-guard.rs"
  cargo clippy --release --locked -p memora-code --all-targets --features local-model -- -D warnings
  cargo test --release --locked -p memora-code --features local-model
  cargo test --release --locked -p memora --test task_context
  export MEMORA_TASK_LINKS=1 MEMORA_TASK_COVERAGE=1 MEMORA_TASK_ABSTAIN=1
  cargo test --release --locked -p memora --test task_context
  python scripts/check_mcp.py "$final"
)
```

只复核标签可读性时不设 AGENT_COORDINATES，单独运行 check_frozen_sources。verify_facts.py 按 Python AST 检查声明和默认值，并用 inspect.Signature.bind_partial 检查第一实参与形参的对应关系。它会跳过 typing.overload 声明。负例没有可执行的“不存在”断言。

## 历史差异

保留同一工作树内容、身份与日期，仅改变一次提交标题，观察 HEAD 对返回结果的影响。INDUSTRY_DATA 指向 [#285](https://github.com/phodal/memora/issues/285) 所附行业调研离线材料的 data 目录。缺少该附件时仍可用已存 controls.tsv 查看逐题位图。

```sh
build_revision b4bc3b24
build_revision 0bbd8968
git clone -q "$work/frozen/ignore" "$work/alternate"
GIT_COMMITTER_DATE='@1798350449 +0800' git -C "$work/alternate" \
  -c user.name=Research -c user.email=sample@example.invalid -c commit.gpgsign=false commit --amend -qm Snapshot
python history.py "$work/bin-b4bc3b24" "$work/bin-0bbd8968" "$work/frozen/ignore" \
  "$work/alternate" "$INDUSTRY_DATA" "$out/controls.tsv"
python report.py "$out"
```

## 补充的短问法检查

正式评测外，使用 issue 中的中文短句另跑三次独立会话。核对时参照原回归第 11 题的三个坐标。脚本只在评分时使用这些坐标。短问法的实际含义较宽，不以此更改 20 题的成绩。

```sh
python original.py "$final" "$work/frozen/ignore" "$work/short"
```

当三个短问法会话均无最终回答时，另换目录把模型的 output 上限从 384 提至 2048，再跑相同的三次会话。检索预算仍为首查 4K。此为诊断，原回答与分母保持不变。

```sh
python original.py "$final" "$work/frozen/ignore" "$work/long" 2048
```

用相同的短问法和实际改写交叉比较三个配置，隔离 Agent 自行重写的影响。

```sh
cp "$work/short/original.tsv" "$out/original.tsv"
cp "$work/long/original.tsv" "$out/original-long.tsv"
python short_queries.py "$final" "$work/frozen/ignore" "$out"
```
