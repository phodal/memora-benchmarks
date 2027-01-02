# 对比代码检索 MCP 的返回结构和会话证据

`scripts/benchmark_context_mcp.py` 直接调用 MCP，比较固定提交上的源码证据。`scripts/check_context_sessions.py` 离线核对 Agent CLI 实际收到的文本。两者都不自动判定自然语言答案是否正确。

## 准备固定输入

使用 Python 3.11 或更高版本，安装 `tiktoken`。首次加载 `cl100k_base` 可能需要下载分词表。从 `memora-benchmarks` 根目录运行以下命令。示例假定相邻的 `../memora` 是支持 `code.context` 编号格式和 trace 的 Memora 源码仓库，可用 `MEMORA` 指定其他路径。默认只调用本地 Memora，无需登录外部服务。请只选择获准参与相应评测的仓库。

```sh
umask 077
MEMORA=$(cd "${MEMORA:-../memora}" && pwd)
python3 -B scripts/test_context_mcp.py
D=$(mktemp -d)
cargo build --release --locked --manifest-path "$MEMORA/Cargo.toml" --target-dir "$MEMORA/target" --bin memora
bin="$MEMORA/target/release/memora"
mkdir -p "$D/checkouts/example"
git clone --quiet --no-local "$MEMORA" "$D/checkouts/example/repo"
root="$D/checkouts/example/repo"
rev=$(git -C "$root" rev-parse HEAD)
file=crates/code/src/search/context.rs
line=$(grep -n '^    pub fn context_numbered(' "$root/$file" | cut -d: -f1)
printf 'id\tproject\tsha\tquery\tanchors\n' > "$D/cases.tsv"
printf 'q1\texample\t%s\t%s\t%s:%s\n' "$rev" 'context_numbered' "$file" "$line" >> "$D/cases.tsv"
python3 scripts/benchmark_context_mcp.py "$bin" "$D/cases.tsv" \
  "$D/checkouts" "$D/local" --compare-formats
```

每个项目放在 `CHECKOUTS/<project>/repo`。TSV 使用 UTF-8、制表符和带表头的标准 CSV 引号规则。`id` 全局唯一。`sha` 是完整提交号。`anchors` 是空格分隔的 `相对路径:行号`，路径不能有空格。行号从 1 开始，选择能证明结论的非空行。先冻结提交、题目和证据，再开始调优。保留独立题目做盲测。改写同一道题只能说明措辞稳定性。

脚本在调用前核对提交、仓库根、工作区、未跟踪及被忽略文件。只在专用副本里运行，停用会写入这个目录的其他工具。默认在全新的输出目录构建本地索引。`--reuse-index` 会改用 `CHECKOUTS/<project>/index.db` 和同级 `home`，需要预先针对同一绝对路径和提交建好索引。

## 在线比较与固定追问

`--auggie` 显式启用 `auggie --mcp --mcp-auto-workspace`。这个本地 stdio 进程会执行云端索引。事先确认仓库内容和问题均允许发送，并在终端完成登录。脚本每个仓库先发一个不计分的预热请求，等到索引完成日志再开始计分。输出含私有查询、路径和源码，请勿提交或分享原始目录。

```sh
python3 scripts/benchmark_context_mcp.py "$bin" "$D/cases.tsv" \
  "$D/checkouts" "$D/live" --compare-formats --auggie "$(command -v auggie)"
python3 scripts/benchmark_context_mcp.py "$bin" "$D/cases.tsv" \
  "$D/checkouts" "$D/recheck" --compare-formats --reference "$D/live"
```

`--reference` 读取已完成的在线结果，校验输入及 `calls.jsonl` 指纹，仅重跑 Memora。`--replay queries.tsv` 可以在两条命令中加入相同的追问序列。列名是 `id`、`arm`、`call`、`query`。每条 `arm` 必须覆盖每道题，`call` 从 1 开始连续编号，第一问和题目逐字一致。`direct` 留给单次直调。每个引擎内相同题号、相同查询只发一次请求。分组时按每条追问路径的逻辑调用累加。冻结追问和让 Agent 实时选择下一问是两种实验。

## 阅读数据

- `calls.jsonl` 保存本轮实际调用的查询、`content[0].text`、`structuredContent` 是否存在和 MCP 往返时间。冻结时，Auggie 原文保留在 `--reference` 指定的目录。
- `manifest.json` 只在完整跑通后写入，记录二进制、输入、提交、分词器、日志指纹以及在线或冻结模式。新一轮请使用新目录。
- `scores.tsv` 每行对应一次逻辑调用。`paths`、`full`、`capped` 按预设证据顺序用 `1` 表示命中。文件名匹配只算 `paths`。完整命中要求路径、原始行号和去掉首尾空白的整行内容都相符。脱敏行不计命中。`new` 按本题本路径累计去重。
- `summary.tsv` 的 `full` 和 `capped` 是每题取各次调用并集后再相加。`*_complete` 是全部证据都出现过的题数。Auggie 同时记录原文与 4,096 个 `cl100k_base` token 前缀，超限时丢掉切口所在的未完成行。紧凑 Memora 结果另验每条源码、4 个目标文件、8,192 源码字节及 4,096 响应 token 上限。这里只计算工具正文，不含模型输入、系统提示和最终回答。
- `ranges` 是返回片段数。Auggie 按 `Path` 和连续行号重建。`short_ranges` 最多 3 行。`named` 和 `gaps` 只统计显式符号名和缺口。`unique_lines` 在单次调用内按路径和行号去重，汇总时按调用求和。`source_tokens` 对展示顺序下的源码行用换行连接后重新分词，差值只近似表示格式成本。
- `mismatch` 包括无法与固定提交核对的行，`partial_last` 单列最后一行只有源码前缀的响应次数。两项在预算对齐之前统计。单独记录 `redacted`。`source_sha256` 对有序的路径、行号和原始行文本计算指纹。先比较这个值，再讨论纯格式差异。`sha256` 对应完整工具文本。

`MEMORA_CONTEXT_TRACE=1` 会在本地 MCP 的 stderr 写入 `memora.context ` 加一行 JSON。`selection.candidates` 是通过文件检查的候选符号，`selection.primary` 是补充前的片段，`delivered` 是格式裁剪后的实际范围。候选符号可能比展示片段大。结合 `budget`、`source_bytes`、`truncated` 和耗时识别证据在哪一步消失。日志带文件路径，按私有数据处理。对其他服务，只能根据请求、响应和客户端日志描述可见行为。

## 核对真实会话

为两个引擎分别开干净会话，固定 Agent 版本、模型、提示、可用工具及调用上限。只提供待测 MCP 的一个工具，限制其他读文件途径。首问逐字相同，允许随后自主追问。记录超额调用、工具错误、拒答和被截断的回答。云端 Agent 也会收到查询及工具正文，应另行确认授权。

离线核对器读取 `SESSIONS/<id>-ctx` 与 `SESSIONS/<id>-aug`。每个目录需要两份记录。

- `wire.jsonl` 每行是 `[单调时钟纳秒, "in" 或 "out", JSON-RPC 消息]`。`in` 为请求，`out` 为响应。一次连接内的调用 ID 唯一。
- `events.jsonl` 使用 Qoder CLI 的 `stream-json` 格式，保留 `assistant` 的 `tool_use`、`user` 的 `tool_result` 和最终 `result`。工具名以 `__code_context` 或 `__codebase-retrieval` 结尾。要求每个成功结果是一段文本。代理可注入编号模式或目录参数，须记录各组配置。

```sh
python3 scripts/check_context_sessions.py "$D/cases.tsv" "$D/checkouts" \
  "$D/sessions" "$D/audit"
```

`calls.tsv` 的 `source_bytes` 记录 Memora 请求显式传入的源码字节数。扩展请求按该值核验，不套用紧凑模式的 4,096 token 上限。重放只复制查询文字，统一使用紧凑模式。

`calls.tsv` 和 `sessions.tsv` 保留逐次新增证据、重复行、失败数、首轮与并集以及原始文件和答案的指纹。MCP 按 JSON-RPC 请求 ID 配对，Agent 按 `tool_use.id` 和 `tool_result.tool_use_id` 配对。两侧比较每个查询对应的正文或失败状态及出现次数，允许并行返回次序不同。同一查询的重复调用只能核对返回集合。这个检查能发现漏页、改写和不同查询间的错配，不能证明模型使用了某一行。逐题复核时对照最终答案、工具原文和固定提交，单独记录回答遗漏、错引以及条件顺序错误。验证格式效应时使用同一工具名、同一组源码及顺序，只替换渲染方式。保留所有失败记录，并同时报告有效配对分母。

### 对照原答与多行证据

一条结论可能同时需要调用点、分支和测试断言。用 `--claims private.jsonl` 单独检查这些证据组，无需改动初始题表。每行一个对象，`id` 对应题号，`group` 是题内唯一的短标识，`anchors` 与题表格式相同。以下示例检查跨文件的两行源码。

```json
{"id":"example","group":"retry","anchors":"src/job.rs:21 tests/job.rs:38"}
```

若还要核对原答摘录，可在同一对象中加入 `ctx` 或 `aug` 字段。每侧填入 `sessions.tsv` 中该份原答的 `answer_sha256`，以及非空的 `quotes` 数组。每个元素形如 `{"line":3,"text":"重试仍在等待"}`。行号从最终 `result` 字符串的第一行起算，包含空行。脚本要求摘录逐字出现在指定行，且整份答案的指纹一致。原答有变化时，保留旧记录，在新文件中复核新答案。

```sh
python3 scripts/check_context_sessions.py "$D/cases.tsv" "$D/checkouts" \
  "$D/sessions" "$D/reviewed" --claims "$D/private.jsonl"
```

`claim-evidence.tsv` 仅包含合规配对。`files` 按证据顺序标记文件是否出现，`first_by_anchor` 记下首次提供每条完整源码行的成功请求序号。`first_complete` 表示累计收齐整组的最早请求，`same_call` 和 `same_range` 分别表示同一响应和同一连续片段收齐的最早请求，`0` 表示未满足。`verified_quotes` 只统计通过核验的摘录数。输出不含摘录原文或源码。

按组比较时，先分开两侧都拿到、仅一侧拿到、都没拿到的情况，再检查条件、先后顺序、适用范围和测试实际断言。摘录核验只确认原话出处。人工判断应保留理由，并单独列出事后追加的组，避免把它们混入预设分数。

### 固定两边的真实追问

给核对命令添加 `--export-replay` 会把合规配对中成功调用的完整查询另存为 `replay.tsv`。默认只保留核对指标和指纹。导出文件可能含私有代码。以下操作在本机重放两条路径，生成新目录。

```sh
python3 scripts/check_context_sessions.py "$D/cases.tsv" "$D/checkouts" \
  "$D/sessions" "$D/checked" --export-replay
python3 scripts/benchmark_context_mcp.py "$bin" "$D/cases.tsv" \
  "$D/checkouts" "$D/replayed" --replay "$D/checked/replay.tsv" --compare-formats
```

`arm` 表示真实追问来自哪一侧。使用 `--allow-unpaired` 时重放要换用同一输出目录的 `paired-cases.tsv`，单侧记录不会混入。要对比两端，可以在获准的仓库和查询上按前文启用 `--auggie`，后续版本沿用首次在线结果。重放只复测检索，不生成新答案。

`calls.tsv` 的 `missing_before` 按成功请求发出顺序计算此前仍缺少的标注数。`prior_pending` 表示请求发出时有更早的成功调用尚未返回。`sessions.tsv` 的 `open_followups` 只统计首问之后、此前尚未收齐标注的成功请求，`adding_followups` 和 `overlapping_followups` 分别统计其中有新增标注和有时间重叠的请求。并发请求不能当成已阅读上一步结果后的决策。标注之外的上下文也可能影响结论。

### 保留未配对尝试

默认模式要求全部样本通过核验。遇到额度耗尽、会话中断或首问被改写，可用新目录单独汇总合规配对。

```sh
python3 scripts/check_context_sessions.py "$D/cases.tsv" "$D/checkouts" \
  "$D/sessions" "$D/partial-audit" --allow-unpaired
```

- `attempts.tsv` 逐题逐侧记录状态、已核验成功响应数和可用日志的指纹。`agent_error` 表示客户端以错误结束，`no_tool_calls` 表示会话已结束且两份日志均无工具调用。`unfinished` 包括写到一半的末条事件。`missing_events`、`missing_wire` 和 `First query changed` 也会单列。首问失败后改问其他问题或全部调用失败，记为 `No successful verbatim first call`。
- `calls.tsv` 和 `sessions.tsv` 只收录两侧都通过的题。仅在同时指定 `--export-replay` 时才写入含原始问题的 `paired-cases.tsv` 和 `replay.tsv`。仅一侧合规时，其成功响应进入 `unpaired-calls.tsv`。没有此类响应时不生成该文件。零配对时仍写尝试表和可用的单侧记录，随后以非零状态退出。
- 已结束的成功会话中，重复 ID、缺失响应、工具正文错配或不符合约定的格式都会使核验失败。首问被改写也不能掩盖请求和结果不一致。仓库或标注异常同样会终止核验。

报告须同时列出计划题数、有效配对数和单侧记录数。重试写入独立目录，保留原始失败记录并标注哪些结果来自补测。固定追问重放时应记录每条路径由哪侧生成，单独列出首问和累计命中。重放不能补出缺失的 Agent 原答。对同一输入反复请求在线服务可能拿到不同片段，比较版本时请固定同一份 `--reference`。
