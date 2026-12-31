# Changelog

## 0.2.0

Requires **minimal 1.2** (protocol vendored from v1.2.0); 1.1 servers are no
longer supported.

- **Connection:** the client holds the server's `Presence` stream for its
  lifetime (the `Ping` heartbeat is gone); a server that is shutting down
  hands over to the next one. A server without `Presence` raises
  `VersionMismatch`.
- **Shared sessions:** every `query()`/`command()` carries a unique request
  id and asks for a turn of its own (`own_turn`). `receive_response()`
  follows this client's turn only (a port of the C++ client's
  `OwnTurnScope`), answers only this client's prompts, and raises
  `TurnRefused`, `TurnWithdrawn` or `EventsLost` when the turn can't end
  normally. `interrupt()` cancels this client's turn by its id.
- **Launched runs:** `SessionLaunched` / `SessionLaunchEnded` replace
  `SubagentStarted`; owned runs are attached (once), unowned ones are not.
- **Protocol changes:** `ThinkingBlock.redacted` (signature/data are gone),
  `ErrorEvent.plugin/code/request_id`, `ResultMessage.stop_plugin/stop_code`,
  `ResyncRequired` snapshot and turn fields, `ConfirmationRequest.safe_option`
  (the default answer now), `SessionMetadata` retention fields,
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

## 0.1.0

Initial release: sessions over gRPC, streaming, permission/prompt callbacks,
Python tools through the `sdk-tools` plugin, `AgentDefinition`, sync facade.
