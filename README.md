# minimal-sdk

A Python SDK for [minimal](https://github.com/lim8en1/minimal), the agent harness. You can use it to:

- drive sessions from Python: send prompts, stream replies, answer permission
  prompts, resume and fork sessions;
- give the model tools written in Python, which run in your process.

```python
import asyncio
from minimal_sdk import query, AssistantMessage


async def main():
    async for message in query("What's in this repository?"):
        if isinstance(message, AssistantMessage):
            print(message.text)


asyncio.run(main())
```

The SDK talks to the local minimal server over gRPC, the same protocol the
`minimal` TUI and `minimal run` use; use the SDK release that matches your
minimal (see [Versioning](#versioning)). If no
server is running, the SDK starts one, and the client holds the server's
`Presence` stream while it is connected (the server exits soon after its last
client leaves).
It finds the binary in this order: `server_bin=`, then `$MINIMAL_SERVER_BIN`,
then `minimal-server` on `PATH`.

## Install

Python 3.10 or newer, on Linux or macOS. The SDK is not on PyPI yet; install
it from git with uv, at the release that matches your minimal:

```sh
uv add git+https://github.com/lim8en1/minimal-sdk --tag v1.3.0
```

For minimal 1.2, use `--tag v1.2.0`; for a minimal built from `main`, the
SDK's `main` (`--branch main`).

## Versioning

The SDK's version follows minimal's. A release (`1.2.0`, `1.3.0`, ...)
speaks exactly that minimal release's protocol and preset format, and is
tagged when minimal tags the release. Between releases the SDK's `main`
tracks minimal's `main` (a `.dev` version, e.g. `1.4.0.dev0`) and may need a
minimal built from `main`. `minimal_sdk/_proto/SOURCE` and `MINIMAL_VERSION`
record the minimal revision and version the protocol was taken from.

## Sessions

```python
from minimal_sdk import MinimalClient, Options, PermissionAllow, PermissionDeny


async def can_use_tool(request):  # every "ask" permission lands here
    if request.tool_name == "bash" and "rm " in request.summary:
        return PermissionDeny("don't delete things", stop_turn=True)
    return PermissionAllow()


options = Options(agent="build", cwd="/path/to/project", can_use_tool=can_use_tool)

async with MinimalClient(options) as client:
    async with await client.create_session() as session:  # exiting terminates it
        await session.query("Run the tests and fix what fails")
        async for message in session.receive_response():
            print(message)
        await session.query("Now summarize the change")
        async for message in session.receive_response():
            print(message)
```

- **`receive_response()`** yields this client's turn, up to its
  `ResultMessage`. If the turn started launched runs (subagents) or
  background work, it keeps reading, through the wake turns that work causes,
  until the session is idle, as `minimal run` does. It raises `TurnRefused`
  if the server refused the turn (an unknown model, say), `TurnWithdrawn` if
  another client withdrew it while queued, and `EventsLost` if a gap in the
  stream swallowed part of it (the transcript, `messages()`, has it all).
- **Item types.** Items are `AssistantMessage` (assembled from the stream),
  `ResultMessage`, and events such as `ToolExecution`, `SessionLaunched`,
  `ErrorEvent`, `Compaction` and `SessionIdle`. With
  `include_partial_messages=True` you also get the raw `StreamEvent` deltas.
- **Launched runs (subagents).** A run a turn of yours launches and owns is
  attached automatically; its output arrives in the same iterator, tagged
  with the child's `session_id`. Set `include_subagent_messages=False` to
  hide it. A run that is not owned (one a tool's process started) has a
  client of its own and is not followed.
- **Shared sessions.** Several clients can drive one session (`resume()` on
  a session another client has open joins it). Each `query()` carries its
  own request id, so `receive_response()` ends on *your* turn only, another
  client's prompts are left to that client, and `interrupt()` cancels your
  turn by its id, never someone else's. `receive_messages()` still shows
  everything the session does.
- **Permissions.** Without `can_use_tool`, sessions run in `allow_only` mode:
  every "ask" becomes a deny, because no human is attached. You can also set
  `permission_mode="bypass"`.
- **Run limits:** `Options(max_steps=20)` caps tool rounds per turn, and
  `plugin_options={"cost-tracker": {"max_usd": 5}}` passes options to plugins'
  round gates. A turn a guard or budget stops ends with `stop_reason ==
  "guarded"`. A provider retry arrives as a `Notice` with `retry` set; the SDK
  drops the failed attempt's unfinished message itself.
- **Other session controls:** `session.interrupt()` (this client's turn;
  `include_queued` drops only the turns this stream queued), `set_paused()`,
  `rewind(seq)`, `command("compact")`, `messages()` (the stored transcript).
- **Client calls:** `client.resume(id)`, `client.fork(id, model=...)`,
  `client.list_sessions()`, `list_models()`, `list_agents()`, and
  `plugin_call()` / `plugin_subscribe()` for any server plugin's endpoint.

### Blocking API

```python
from minimal_sdk import SyncClient, query_sync

for message in query_sync("hello"):
    print(message)

with SyncClient() as client, client.create_session() as session:
    for message in session.run("hello"):
        print(message)
```

## Python tools

```python
from minimal_sdk import AgentDefinition, Options, Toolset, query, tool


@tool
def lookup_order(order_id: str) -> str:
    """Fetch an order from our database."""
    return db.orders.get(order_id).to_json()


orders = Toolset("orders", [lookup_order])
agent = AgentDefinition(prompt="You answer questions about orders.", toolsets=[orders])

async for message in query("Where is order 1234?", Options(agent=agent)):
    ...
```

The model sees the tool as `sdk__orders__lookup_order`.

- **Schema.** The input schema comes from the type hints: `str`, `int`,
  `float`, `bool`, `list[...]`, `Literal`, `Enum`, `TypedDict`, dataclasses,
  `Optional`, and `Annotated[T, "description"]`. The description comes from
  the docstring. To set the schema yourself, pass
  `@tool(input_schema={...})`; the function then receives one dict.
- **Function types.** Tools may be sync (run in a thread) or async.
- **Return values.** A tool returns text, any JSON-able value, or
  `ToolResult(content, is_error=..., display=...)`. An exception becomes an
  error result.
- **Context.** A parameter annotated `ToolCall` receives the call's context.
- **Cancellation.** If the turn is cancelled, the server tells the SDK, which
  cancels the tool's task. An async tool stops at its next `await`. A sync tool
  runs in a worker thread, which Python cannot interrupt: its result is simply
  discarded, so make long sync tools async if they must stop promptly.

**How it works.** The server's bundled `sdk-tools` plugin publishes each
toolset as tool source `sdk`. The plugin pushes each call to this process,
and the SDK sends back the answer. Every session the client opens is bound to
it, subagent children included, so that session's calls run here, even when
other programs serve a toolset of the same name.

**Using a toolset from your own preset.** An `AgentDefinition` is written as
a preset file named after a hash of its content (`sdk-<hash>.md`, hidden) in
minimal's config dir. If you would rather use a hand-written preset, give it
`plugins: {sdk-tools: {options: {toolsets: [orders]}}}` and pass `Options(agent="mypreset",
toolsets=[orders])`. TUI sessions can use those tools too, while a program is
serving them.

**What an AgentDefinition may use.** minimal presets name what they take
from each plugin in one `plugins:` map (`{enabled_tools, permissions,
options}` per plugin); an `AgentDefinition` builds it for you. Nothing set
means no tools:

```python
AgentDefinition(
    prompt="...",
    tools=["read", "grep", {"bash": "ask"}],  # built-ins, through their plugins
    toolsets=[orders],  # sdk-tools: {options: {toolsets: [...]}}
    mcp_servers=["github"],  # mcp: {options: {servers: [...]}}
    subagents=["explore"],  # subagents: {options: {allowed: [...]}}
    plugins={"tools-python": {"enabled_tools": [], "options": {"packages": ["numpy"]}}},
)
```

`plugins` also takes a list of plugin names (every tool each registers), or
`{"tools-bash": {...}}` with a plugin's permission slice.

## Monitoring

```python
async with MinimalClient() as client:
    # Follow a running session read-only (like `minimal watch ID`): it sees
    # everything, answers nothing, and follows the session across a resume.
    watched = await client.watch(session_id)
    async for message in watched.receive_messages():
        print(message)
    await watched.promote()  # take it over: now it can query()

    # Live status of a whole unit (a session and everything it launched) or
    # a run group, without transcripts.
    async for status in client.watch_status(root_session_id=session_id):
        for member in status.waiting():  # parked on a prompt
            print(member.session_id, member.pending_prompt_kind)
```

To answer a waiting member, `client.attach(member.session_id)`: the server
replays its prompt to your callbacks. `list_sessions()` filters by
`live_states=["waiting"]`, `outcomes=["failed"]`, a unit or a parent, and
`get_session()` carries the last turn's `outcome` (stop reason, failure,
result).

## Runs, groups and budgets

```python
group, _ = await client.groups.create("nightly", budget_usd=20)  # one budget for all
options = Options(group=group.group_id, budget_usd=2)  # and one per run
async for message in query("audit the repo", options):
    if isinstance(message, ResultMessage) and message.stop:
        print("stopped:", message.stop)  # e.g. cost-tracker.run_budget
        print(message.stop.budget_exceeded, message.stop.looping)
print(await client.costs.totals(group=group.group_id))
```

- **Run groups** collect the sessions of one fan-out: one status
  (`running|ok|partial|failed`, which the tool running the group sets; or
  `done`, set by the server when it closes an abandoned group), a title, and plugin options every member
  inherits. `groups.create/get/list/update/delete`; join with
  `Options.group` (a name, an id, or `"new:NAME"`).
- **Budgets** are cost-tracker's: `Options.budget_usd` per run, a group's
  `budget_usd` across its members. A turn that would pass one ends with
  `stop_reason == "guarded"` and a stable `stop` code. An unpriced model can't
  be checked and fails closed (`run_budget_unchecked`).
- **Costs:** `client.costs.totals(session_id)` (with its subagents) or
  `totals(group=...)`, and `costs.subscribe()` for live totals.

## Typed results and JSON contracts

```python
@dataclass
class Verdict:
    ok: bool
    reason: str


verdict = await query_result("Does this diff look safe?", Verdict)
```

`output_type` turns the agent into a node (minimal's `node` plugin): the
model must finish with `submit_result`, and you get the result as that type.

- **Strict output.** The `output_schema` built from the type (dataclasses
  and TypedDicts, nested; `Literal` and `Enum` become enums) is closed and
  fully required at every level, a defaulted field nullable (`null` means
  the default). The server then sends it `strict`, and the provider
  enforces it while decoding. `Any`, open `dict`s and fixed-length tuples
  can't be strict: such a result is still validated, with retries.
  `strict_compatible(output_schema_for(T))` tells which you get.
- **JSON input.** `input_type=T` gives the node an `input_schema`, and the
  prompt may be a value (a dataclass instance, a dict), sent as JSON. The
  server checks it before the model runs; a bad one raises `InputRejected`.
  Without `input_type`, the prompt is free text.
- **Outcomes.** `report_failure` raises `RunFailed`, and so does a result
  that doesn't fit the type. A result submitted on the last round the step
  limit (`extra={"steps": N}`) allowed raises `PartialResult`, carrying the
  output and the session to resume, unless `allow_partial=True`.
- **The node's context** is its instructions and your permission rules
  only: no `AGENTS.md` and no saved memory, so it behaves the same in any
  directory. `result_description` tells the model what a good result is.
- **Named node presets** (`Options(agent="node-extract")`) keep their own
  contracts; `output_type` still converts the result.

Nodes chain naturally: one node's output type is the next one's input
type, and plain code between them checks what a schema can't express and
transforms the value. `examples/13_node_pipeline.py` does exactly that.
With `AgentDefinition(input_schema=..., output_schema=...)` you can write
node presets by hand (`minimal_sdk.contracts` builds both schemas from types).

## Session control

- `session.set_model("provider/model")` and `session.set_agent(...)` (a name
  or an `AgentDefinition`) switch the session at the next turn boundary; a
  refusal raises.
- `Options.retention` picks a retention class for new sessions
  (`client.retention_classes()` lists them); `session.set_retention(...)`
  changes one. `Options.origin` is `"headless"` by default.
- `Options.launched_by=parent_id` nests new sessions under another one;
  `delete_session()` deletes a session's launched runs too unless
  `keep_launched=True`.
- **Project trust:** an untrusted directory's sessions run without its
  `AGENTS.md` and `.minimal/` content. `client.trust.status(cwd)` says where a
  directory stands; `client.trust.decide(cwd, trust=True)` records an answer.
  The SDK never decides on its own: it's the user's call.

## Development

```sh
uv sync
uv run ruff check . && uv run ruff format --check .  # lint and format
uv run mypy                                          # types (strict)
uv run pytest                                        # unit tests (fake server)
MINIMAL_BUILD=<minimal>/build uv run pytest          # + integration, real server
scripts/sync_proto.sh <minimal>                      # re-vendor the protos
```

`<minimal>` is a checkout of [minimal](https://github.com/lim8en1/minimal)
(built, for the integration tests).

- **CI** (`.github/workflows/ci.yml`): lint, format and types, the unit
  suite on Python 3.10–3.13 (Linux) and 3.12 (macOS), a package build, a check that the vendored protos and generated
  code match the pinned minimal revision, and -- on main and on demand -- an
  integration job that builds minimal at that revision and runs the live
  suite.
- **Examples:** `examples/` holds ten runnable flows -- streaming, a
  conversation, Python tools, permissions, `ask_user`, typed results,
  subagents, a budgeted fan-out with live status, a shared session, and the
  blocking API. `uv run python examples/run_all.py` live-tests them against a
  real server (see `examples/README.md`).
- **Protos.** The protos in `proto/` are copied from minimal. The revision they
  came from is in `minimal_sdk/_proto/SOURCE`.
- **Version checks.** The C++ client checks the server's `abi_tag`. A Python
  client can't reproduce that tag, so compatibility depends on keeping the
  vendored protos in step with the server.
