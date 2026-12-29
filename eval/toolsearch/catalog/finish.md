# English follow-up on missing answers

[Memora #292](https://github.com/phodal/memora/pull/292) keeps task focus opt-in. This study tests the incremental effect of changing two usage descriptions with focus **already enabled**. It cannot establish superiority over the default.

## Selection and controls

The [fourteen budget probes](english.md#four-versus-six-configured-steps) plus all five prior strict losses and both new silences from the [English crossover](english.md) give 18 distinct development tasks. They deliberately overrepresent failures. Each arm uses a fresh OpenCode 1.18.30 session per task with the same pinned sources, read-only allow-list, question, four steps, 384 output tokens, temperature zero and 90-second process timeout. Order is shuffled by task and arm with seed 29203. The runner uses local Qwen4-35B-A3B with thinking disabled. A second invocation can run alongside the first.

- **focus** uses the guarded release build from [48cfafde](https://github.com/phodal/memora/commit/48cfafde2cef9c4bdbd00c2b5fbc06ed3dd38d82). Its product source matches fedc4114.
- **finish** uses [b7736fd6](https://github.com/phodal/memora/commit/b7736fd6abdc63f29700d9c3bd64d32bf88ce361). The search description tells the agent to cite sufficient excerpts and finish. The read description clarifies when a current handle is necessary. Both arms use MEMORA_TOOL_TASK_FOCUS=1.
- On all 60 English startup snapshots, the default catalog matched the earlier default byte for byte under canonical JSON. Focus tool names and input schemas matched the previous focus snapshots. Its descriptions added 51 UTF-8 bytes in total. The permission, pin, reconnect, budget and rollback checks in startup.py passed.

## Paired sessions

[All 36 original observations](finish.tsv) include timeouts. A strict pass requires the expected value and source basename in the answer plus joint evidence in one successful call. Restricting the answer to text after the last call gave the same strict scores.

| Measure | Focus | Finish | Added IDs | Removed IDs |
|---|---:|---:|---|---|
| First business call completed | 16 | 16 | 8 | 32 |
| First call contained value | 11 | 10 | 6, 8, 20 | 28, 32, 33, 55 |
| Joint source evidence | 13 | 13 | 8 | 32 |
| Strict | 8 | 9 | 13 | — |
| No text | 7 | 6 | 23, 55 | 13, 20, 57 |
| No terminal text | 8 | 7 | 8, 23 | 13, 20, 57 |
| Failed read in session | 6 | 5 | 20 | 13, 57 |
| Repeated search | 6 | 7 | 8, 23, 56 | 38, 57 |
| Timeout | 2 | 2 | — | — |

Both arms had six failed tool calls. After excluding timeouts, five versus four sessions ended normally without text. The single strict gain came from ID 13. The new silences on 23 and 55 both had supporting evidence. IDs 3, 6 and 7 from the five previous losses passed in both arms. IDs 32 and 47 timed out in both. Of the two previous new silences, ID 20 gained text without passing and 56 remained silent.

### Server incident

The two-slot server encountered Metal memory failures during ID 23 and again on 32. OpenCode recovered on 23 within the original timeouts (78.44 and 85.80 seconds). IDs 32 and 47 timed out during the failures and server reconfiguration. The last two pairs used one slot with the same context per slot. No failed row was replaced. Compare the first 13 pairs before the incident separately. Strict was 8 → 9, no text 3 → 2, no terminal text 4 → 3 and first evidence 9 → 9. Latency is confounded by machine load. These small differences are insufficient to enable focus by default.

## Reproduction

Follow the [original setup](english.md#reproduction) for sources, binaries and the two-slot model server. Set FOCUS and FINISH to the release binaries identified above. For the incident replay and separate continuation diagnostic, use one slot with `--ctx-size 24576 --parallel 1 --ubatch-size 128 --batch-size 512` and the same model, template and disabled thinking. Do not simulate failures.

```sh
P=eval/toolsearch/catalog
python3 -B -m unittest discover -s "$P" -p 'test_*.py'
python3 -B "$P/startup.py" "$FOCUS" "$FINISH" > "$OUT/startup.tsv"
python3 -B "$P/english_catalogs.py" "$FOCUS" "$FINISH" > "$OUT/catalogs.tsv"
python3 -B "$P/finish.py" "$SOURCES" "$FOCUS" "$FINISH" "$OUT/finish.tsv"
python3 -B "$P/finish_report.py" "$OUT/finish.tsv"
head -27 "$OUT/finish.tsv" > "$OUT/before.tsv"
python3 -B "$P/finish_report.py" "$OUT/before.tsv"
python3 -B "$P/recovery.py" "$SOURCES" "$FINISH" "$OUT/recovery.tsv"
python3 -B "$P/finish.py" "$SOURCES" "$FOCUS" "$FINISH" "$OUT/incident.tsv" --incident
python3 -B "$P/finish_report.py" "$OUT/incident.tsv"
```

## Client continuation diagnostic

The [diagnostic](recovery.py) starts 18 new sessions using the revised focus build. Only a normal stop with no text after the last tool, no client error and no timeout can trigger a single extra turn. OpenCode resumes the original isolated session with MCP removed and all tool permissions denied. The follow-up asks for a response using the available information and an explicit acknowledgment of insufficient evidence. It contains no labels or task-specific hint. The runner checks session identity and rejects tool events in successful continuations. The extra process has its own 90-second limit. This consumes additional time and tokens and is outside the primary comparison.

Combined strict requires evidence from a single successful original call plus both answer fields in the continuation for recovered cases. A preface, an unsupported answer or a bare filename cannot satisfy that check. The Memora server does not control OpenCode turns. No automated retry was added to the product.

[All 18 diagnostic sessions](recovery.tsv) completed with no timeouts or client errors. Six returned no text, and two more ended after a preface. All eight continuations returned text in the same session without a tool event. Only three recovered a strict answer (38, 55, 33). Four had no joint supporting evidence to begin with (60, 6, 57, 56). ID 23 had evidence but still failed. Strict went from 10/18 on the initial turn to 13/18 including follow-ups. The eight extra turns took another 6.50–17.69 seconds each, with a median of 12.56 seconds. The small sample does not establish how often a second turn would help on other clients or workloads.

For integration work, separate missing terminal text from missing evidence. A client can detect a normal stop without text since the last tool and offer a bounded continuation using existing context. It should keep timeouts and errors visible, respect the original budget and avoid silently repeating actions. A continuation alone cannot supply absent source evidence.

## Independent replay of the interrupted pairs

[Ten additional fresh sessions](incident.tsv) repeated all five pairs from the first interruption onward in their original order. No timeouts or client errors occurred. IDs 32 and 47 passed on both arms. Both arms on 23 returned the matching source evidence and stopped without text. Strict stayed at 2/5 in both arms, with no paired gains or losses. No text fell from 2 to 1 because 56 gained a preface. No terminal text fell from 3 to 2 because 57 gained an unsupported response. These changes illustrate why a text event cannot be counted as a successful answer.
