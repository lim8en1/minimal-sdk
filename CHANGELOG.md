# Changelog

## 1.3.0

Speaks minimal 1.3.0 (protocol from minimal v1.3.0, a3061e125); a 1.2
server is not supported (the preset format changed).

- The protocol is synced from minimal v1.3.0.
- **Presets name their plugins in one `plugins:` map** (minimal 1.3 removed
  a preset's `tools:`, `plugins:` list, `tool_config:` and `tool_sources:`).
  `AgentDefinition` renders the map: `tools` are offered through the plugin
  that registers each (`TOOL_PLUGINS`), `toolsets`/`mcp_servers` become the
  `sdk-tools`/`mcp` options, node schemas the `node` options. New:
  `AgentDefinition.subagents` (the `subagents` plugin's `allowed`), `plugins`
  also takes the map itself, and `plugin_entries()` returns it.
  `extra["tool_config"]` still works (each namespace becomes that plugin's
  options); `extra` may no longer set `tools` or `tool_sources`. A `//` key
  in a permission slice is refused (the server refuses it anywhere in a
  preset), and a tool no bundled plugin registers must be named through
  `plugins={"<plugin>": {"enabled_tools": [...]}}`. Needs minimal 1.3.
- **JSON contracts (nodes).** Output schemas built from types are strict:
  closed, every key required, a defaulted field nullable (`null` is the
  default), so the server sends them `strict` and the provider enforces them
  while decoding; `str | None` no longer loses its `null`.
  `strict_compatible()` mirrors the server's check. New: `input_type=` on
  `query()`/`query_result()` (and their sync forms) gives the node an input
  schema and sends a value prompt as JSON (`encode_input`); a rejected input
  raises `InputRejected`, a result submitted on the last allowed round
  `PartialResult` (unless `allow_partial=True`), and a run with no result
  says how it ended. Node presets no longer read `AGENTS.md` or saved memory
  (`context_contributors`), `AgentDefinition.result_description` sets the
  node's `description`, `output_type` works with a named node preset, and
  `Enum` and nested TypedDict results are rebuilt. `minimal_sdk.contracts`
  holds the schema builders. Examples 11-13: JSON in and out, text in and
  JSON out, and a node pipeline.
- `AgentDefinition.subagents` is the subagents plugin's permission list
  (minimal 1.3 replaced its `allowed` option); 1.2's
  `tool_config.subagents.allowed` converts the same way.
- `client.trust` raises `MinimalError` when the server's answer is not a
  JSON object, and `watch_status()` given neither scope says it takes exactly
  one.
- Install with uv from git (see the README); the SDK is not on PyPI yet.
- Development: ruff also runs the asyncio, pytest and blind-except rules and
  checks formatting, mypy runs `--strict`, and CI pins its actions by commit
  (kept current by Dependabot) and runs macOS on pull requests too.

## 1.2.0

The SDK's version now follows minimal's: 1.2.0 speaks minimal 1.2.0's protocol
(this release was developed as 0.2.0).

Requires **minimal 1.2** (protocol vendored from v1.2.0); 1.1 servers are no
longer supported.

- **Connection:** the client holds the server's `Presence` stream for its
  lifetime (the `Ping` heartbeat is gone); a server that is shutting down
  hands over to the next one. A server without `Presence` raises
  `VersionMismatch`.
- **Shared sessions:** every `query()`/`command()` carries a unique request
  id; `query()` also asks for a turn of its own (`own_turn`), and a command
  is followed by its request id. `receive_response()`
  follows this client's turn only (a port of the C++ client's
  `OwnTurnScope`), answers only this client's prompts, and raises
  `TurnRefused`, `TurnWithdrawn` or `EventsLost` when the turn can't end
  normally. `interrupt()` cancels this client's turn by its id.
- **Launched runs:** `SessionLaunched` / `SessionLaunchEnded` replace
  `SubagentStarted`; owned runs are attached (once), unowned ones are not.
- **Protocol changes:** `ThinkingBlock.redacted` (signature/data are gone),
  `ErrorEvent.plugin/code/request_id`, `ResultMessage.stop_plugin/stop_code`,
  `ResyncRequired` snapshot and turn fields, `ConfirmationRequest.safe_option`
  (the back-out option; the SDK answers with it when no `on_confirmation` is
  set), `SessionMetadata` retention fields,
  `StoredMessage.sent_by_session_id`, `MessagePage.pruned`,
  `Compaction.reported_tokens_before`, `CommandInfo.runs_beside_turn`
  (was `read_only`). `SessionInfo` gains the unit (`launched_by_session_id`,
  `root_session_id`, `depth`), `live_state`, `outcome` (`RunOutcome`),
  retention and group fields; `parent_session_id` is gone.
- **Sessions:** `list_sessions()` filters (`roots_only`, `children_of`,
  `root_session_id`, `live_states`, `outcomes`, `agent_presets`, ...) and
  pages by the server's cursor; `delete_session()` deletes launched runs too
  (`keep_launched=True` to keep them) and returns the ids;
  `Options.origin` (default `"headless"`).
- **The stream is closed on `SessionEnded`** (an open stream holds the server).
- **sdk-tools:** a lost toolset race (another client serves the name with
  different tools) now fails `connect()`/`bind()` instead of retrying forever;
  `AgentDefinition` validates `sdk-tools` permission keys as the server does.

### Added (using what 1.2 offers)

- **Monitoring:** `client.watch(id)` follows a live session read-only (an
  observer: answers nothing, follows a resume; writes raise `ReadOnly`) and
  `promote()` takes it over; `client.watch_status(root_session_id=|group=)`
  streams a unit's or group's live member states (`UnitStatus.waiting()`,
  `running()`).
- **Run groups and budgets:** `client.groups.create/get/list/update/delete`,
  `Options.group`; `Options.budget_usd` (per run) and a group's `budget_usd`
  (cost-tracker's `max_usd` / `group_max_usd`); `ResultMessage.stop` (`Stop(plugin, code)` with
  `budget_exceeded` / `looping`); `client.costs.totals()` / `subscribe()`.
- **Typed results:** `query(..., output_type=T)` and `query_result()` run the
  agent as a node with an output schema built from a dataclass or TypedDict
  and return the result as `T` (`RunFailed` on `report_failure`);
  `AgentDefinition(input_schema=, output_schema=)`.
- **Session control:** `session.set_model()` / `set_agent()` (core switches,
  awaited), `Options.retention`, `client.retention_classes()`,
  `set_retention()`, `Options.launched_by`, and `client.trust.status()` /
  `decide()` for project-directory trust (never decided by the SDK itself).
- **Packaging:** `py.typed`, single-sourced version, classifiers, LICENSE;
  ruff and mypy clean; CI (lint, Python 3.10-3.13, package build, protocol
  pin check, integration against a built minimal); examples per area.
- The sync facade covers all of it (`SyncClient.groups/costs/trust`,
  `watch`, `watch_status`, `query_result_sync`).

### Fixed (reviews)

- **Closing a client detaches what it only joined:** sessions from
  `attach()`, a live `resume()` or `watch()` (promoted or not) are detached
  on `close()`, never terminated; only sessions this client owns end.
- **Hangs:** a dead stream writer fails pending writes; `receive_response()`
  ends when its submission is done even if its last event was read elsewhere
  (an event that ends several submissions reaches each); breaking out while
  child output settles loses nothing; a stream end fails a pending
  `set_model`/`set_agent`; a finished stream's prompt tasks are cancelled.
- **Turn scoping:** after an overflow or resumed resync the session-wide scope
  is rebuilt from the snapshot (another client's running turn is no longer
  claimed); commands are always scoped as their sender's (a joined client's
  own command prompts are answered, as in the C++ client); errors belong to
  the turn that caused them (a refusal's error no longer marks the next
  result failed; subagent results carry their errors); a rewind discards a
  half-assembled message.
- **Typed results:** a failed run is kept (detached), not terminated; a result
  that doesn't fit `output_type` raises `RunFailed`; `output_type` must be a
  plain dataclass or TypedDict.
- **Tools:** `typing_extensions.TypedDict` schemas; bare `list`/`tuple`/`set`
  and fixed-length tuples; `Annotated` descriptions on dataclass fields;
  positional-only parameters refused; `ToolHost.close()` stops the
  subscription before cancelling calls (no reconnect after close); a reused
  call id is safe; a handler's own `CancelledError` is answered as an error.
- **Connection:** relative socket and binary paths are made absolute (the
  server runs in `/`); `unix:path` targets; a server handover connects to the
  successor instead of waiting it out (socket identity, as in the C++
  client); every connect failure is a `MinimalError`; start-up `OSError`s are
  `ServerUnavailable`; a fork or session that fails to open after the server
  created it is deleted; JSON-text `cost-tracker` options with `budget_usd`;
  session options no longer share mutable fields with the client's.
- **Sync API:** `SyncSession.ended/cancel_queued/background_tools/rewind_step/redo`
  and `query()`'s request id; `SyncClient.attach/get_messages/run_command/
  plugin_subscribe/server_info`; `delete_session(keep_launched=)` returns ids.
- **Presets:** sdk-tools permission slices must be maps; tool keys over 64
  characters are refused.
- **promote()** binds the session for SDK tool calls (a watcher never binds).
- **Examples:** 04's policy fails closed (no shell syntax, no incomplete
  requests); 08 cleans its group up on failure; `--keep` uses the `keep`
  retention class; `run_all.py` forwards `--keep` and fails on an empty
  selection.
- **CI and tests:** the generated-code check catches new files; an empty
  protocol pin fails; fake-server script errors fail their test; several
  tests tightened so they fail when the behaviour they name regresses.
- **Watching and closing:** `watch()` returns once the server has registered
  the watcher (a fast turn is no longer missed); `Session.close()` defaults by
  role -- a joined or promoted session detaches, an owned one terminates.
- **Subagents:** a continued run (a new launch of a finished child) is
  attached again; a launched run's stream failure reaches its owner's
  response; every child ever bound for tool calls is unbound on close.
- **Resyncs:** the scope repair skips refused, withdrawn and ended turns (as
  the C++ client does); prompts a snapshot no longer lists are abandoned; a
  `set_model`/`set_agent` whose result fell in the gap raises `EventsLost`.
- **Interrupting:** `interrupt(include_queued=True)` also withdraws this
  client's later queued turns.
- **Connecting, as the C++ client does:** one deadline for the lock wait,
  probes and spawn; a raw socket probe (no 2 s wait on a cold start); `~`
  expanded in targets; an unset or relative `$HOME` refused; directory and
  lock errors are `ServerUnavailable`; the spawn log falls back to
  `/dev/null`, and its tail keeps the fatal lines.
- **Options:** session options deep-copy `plugin_options`; a top-level `None`
  plugin option is refused (remove a key on update with `{"key": None}`).
- **Tools:** the tool host keeps retrying after a failed reconnect; a
  protocol mismatch in `hello` fails at once; explicit-schema tools get their
  dict by name.
- **Presets and typed results:** toolset names, null slices and permission
  modes are checked as the server does; fixed-length tuples convert per
  position; `query()` closes its response stream before the session.
- `list_agents()` carries `display_name`; examples 08 and 09 clean up and
  time out instead of leaking or hanging.

## 0.1.0

Initial release: sessions over gRPC, streaming, permission/prompt callbacks,
Python tools through the `sdk-tools` plugin, `AgentDefinition`, sync facade.
