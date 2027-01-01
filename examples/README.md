# Examples

Each example is one flow, runnable on its own against a real minimal 1.2
server (the local one is started if needed). They run in a throwaway sandbox
project with a few files, use retention `scratch` (sessions are purged when
they end; `--keep` uses the `keep` class instead), check their own outcome,
and exit non-zero when it isn't what they expect.

| Example | Flow |
|---|---|
| `01_query.py` | one prompt, streamed (the SDK's `minimal run`) |
| `02_conversation.py` | a multi-turn session, its stored transcript, and a fork |
| `03_python_tools.py` | Python functions as tools the model calls (`@tool`, `Toolset`) |
| `04_permissions.py` | a permission callback: allow a few plain read-only commands, deny the rest (fails closed; a policy hook, not a sandbox) |
| `05_ask_user.py` | answering the agent's `ask_user` questions from code |
| `06_typed_result.py` | a typed result: the run submits a dataclass (`query_result`) |
| `07_subagents.py` | an orchestrator fanning work out to parallel subagents |
| `08_fan_out.py` | parallel runs in a group, with budgets, live status and costs (`--runs N` for more) |
| `09_shared_session.py` | two clients driving one session, and a watcher |
| `10_sync.py` | the blocking API (`query_sync`, `SyncClient`) |
| `11_json_in_json_out.py` | a node with both JSON contracts: a typed input (a bad one is refused before the model runs) and a strict typed result |
| `12_text_in_json_out.py` | free text in, a strict typed result out, checked against the text; a text with nothing to extract ends in `report_failure` |
| `13_node_pipeline.py` | three nodes chained by their contracts, with deterministic checks, a retry, and a code transformation between them |

```sh
uv run python examples/01_query.py                  # one
uv run python examples/run_all.py                   # all, with a pass/fail summary
uv run python examples/run_all.py 07 08 --model P/M # some, on another model
uv run python examples/08_fan_out.py --runs 32      # 32 parallel runs in one group
```

Every example (and `run_all.py`) takes `--model`, `--server` and `--keep`.

**Models.** The examples run on the server's default model; `--model`
picks another one from your `providers.json` (`MinimalClient.list_models()`
lists them). They were verified on `mistral-nemo-chonk-nano@high` (the
single-agent flows, 11-13 included) and `deepseek-v4.1-flash-1214@high` (07 and 08, which
send many parallel requests -- 08 also at `--runs 16` and `--runs 32`). A
small model can word its answers differently; each example checks only what
its flow guarantees.

**What they leave behind.** Sessions are purged at their end (with `--keep`
they are kept, retention class `keep`), 08 deletes its group (even when a run
fails; with `--keep` it keeps it), and the sandbox is removed. Examples that
define agents (`AgentDefinition`) install them as hidden, content-addressed
presets (`sdk-<hash>.md`) in your config dir's `agents/`, reused on every run.
