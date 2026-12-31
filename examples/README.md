# Examples

Each example is one flow, runnable on its own against a real minimal 1.2
server (the local one is started if needed). They run in a throwaway sandbox
project with a few files, use retention `scratch` (sessions are purged when
they end; `--keep` keeps them), check their own outcome, and exit non-zero
when it isn't what they expect.

| Example | Flow |
|---|---|
| `01_query.py` | one prompt, streamed (the SDK's `minimal run`) |
| `02_conversation.py` | a multi-turn session, its stored transcript, and a fork |
| `03_python_tools.py` | Python functions as tools the model calls (`@tool`, `Toolset`) |
| `04_permissions.py` | a permission callback: allow read-only bash, deny the rest |
| `05_ask_user.py` | answering the agent's `ask_user` questions from code |
| `06_typed_result.py` | a typed result: the run submits a dataclass (`query_result`) |
| `07_subagents.py` | an orchestrator fanning work out to parallel subagents |
| `08_fan_out.py` | parallel runs in a group, with budgets, live status and costs |
| `09_shared_session.py` | two clients driving one session, and a watcher |
| `10_sync.py` | the blocking API (`query_sync`, `SyncClient`) |

```sh
uv run python examples/01_query.py                  # one
uv run python examples/run_all.py                   # all, with a pass/fail summary
uv run python examples/run_all.py 07 08 --model P/M # some, on another model
```

**Models.** The single-agent examples default to
`mistral-nemo-chonk-nano@high`; the concurrent ones (07, 08)
to `deepseek-v4.1-flash-1214@high`, which handles many
parallel requests. Pass `--model` to use another one from your
`providers.json` (`MinimalClient.list_models()` lists them).

**What they leave behind.** Sessions are purged at their end (unless
`--keep`), 08 deletes its group, and the sandbox is removed. Examples that
define agents (`AgentDefinition`) install them as hidden, content-addressed
presets (`sdk-<hash>.md`) in your config dir's `agents/`, reused on every run.
