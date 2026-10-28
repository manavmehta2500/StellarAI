# Roblox / Luau offline reference (paraphrased notes)

This is a compact offline guide, not a complete copy of Roblox documentation. Check linked Creator Hub pages for current details; Roblox APIs and Studio settings can change.

## Luau language

Roblox scripts use Luau, derived from Lua 5.1. Luau adds performance improvements, optional/gradual static typing, string interpolation, and generalized iteration. Use `local` for variables and functions unless a global is specifically required. In strict code, use `--!strict` and explicit types as useful; static analysis can catch classes of mistakes before play-testing. Check nil and types at boundaries.

Source: https://create.roblox.com/docs/luau
Source: https://create.roblox.com/docs/scripting

## Data model and placement

The DataModel is the hierarchy of instances in a place. `ServerScriptService` is intended for server-only scripts and modules that should not replicate to clients. `ServerStorage` is for server-only non-script objects. `ReplicatedStorage` is visible to both server and clients; anything replicated can be inspected by clients, so do not put secrets or privileged server logic there. LocalScripts run only in supported client locations; verify an object's parent and execution side when a script appears not to run.

Source: https://create.roblox.com/docs/projects/data-model
Source: https://create.roblox.com/docs/scripting/security/access-control

## RemoteEvents and RemoteFunctions

`RemoteEvent` provides asynchronous one-way communication across the client/server boundary and does not yield. `RemoteFunction` is two-way and its caller yields until a response returns. `UnreliableRemoteEvent` is asynchronous, unordered and unreliable, so it is only suitable for frequent changing data where occasional loss is acceptable. Put shared remotes somewhere both sides can access, commonly ReplicatedStorage. The server receives the sending Player as the first `OnServerEvent` argument. Instances that are not replicated to the receiving side may arrive as nil.

Never trust the client: it can send arbitrary values and fire remotes at arbitrary frequency. The server should validate argument types, lengths, numeric ranges, permissions, ownership, distance, timing, and current game state; rate-limit requests; calculate critical effects on the server; and reject invalid requests. Client UI is not a security boundary. Do not use a client response for security-critical decisions.

Source: https://create.roblox.com/docs/scripting/events/remote
Source: https://create.roblox.com/docs/scripting/security/security-tactics

## Data stores and player data

`DataStoreService` stores persistent data across sessions and is accessed from server Scripts, not LocalScripts. Requests are asynchronous and subject to errors and limits. Use `pcall`, validate values when loading, and design for failures. Common game architecture keeps working data in server memory and reads/writes at lifecycle points rather than on every frame. For concurrent updates, understand `UpdateAsync` semantics and avoid overwriting newer state. Enable Studio API access only for an appropriate test experience when needed.

Source: https://create.roblox.com/docs/cloud-services/data-stores
Source: https://create.roblox.com/docs/cloud-services/data-stores/player-data-purchasing
Source: https://create.roblox.com/docs/tutorials/use-case-tutorials/scripting/intermediate-scripting/save-data

## Events and connections

Roblox scripting is largely event-driven. Connect to relevant events rather than repeatedly polling where practical. Disconnect connections when their owner/system is done; object destruction automatically disconnects many non-deferred connections associated with that object. `Once` is useful when a handler should run only once. Use `task.wait`, `task.delay`, and `task.spawn` rather than deprecated scheduling functions.

Source: https://create.roblox.com/docs/scripting/events

## ModuleScripts and reusable code

A ModuleScript runs when required and returns a value other than nil. Commonly it returns a table of functions. Keep server-only modules in server-only containers. A module in ReplicatedStorage is available to clients, so it cannot keep secrets or privileged logic private. Use modules to encapsulate related logic, but keep client/server trust boundaries explicit.

Source: https://create.roblox.com/docs/scripting/module

## Services and loading order

Retrieve engine services through `game:GetService("ServiceName")`. Roblox does not guarantee all instances have loaded in the order your script assumes. Use `WaitForChild` for expected replicated children, and consider a timeout or explicit error if the object may never be created. For player/character code, handle character respawns and clean up player-specific state when players leave.

Source: https://create.roblox.com/docs/scripting/services
Source: https://create.roblox.com/docs/players

## Test checklist

- Test with Studio's server and more than one client, not only Play Solo.
- Check both server and client Output.
- Test remote spam, malformed arguments, unauthorized actions, respawns, and missing instances.
- Verify that server-owned state remains correct even if a client lies.
- Test DataStore failures and do not mistake one successful local run for persistence guarantees.
- Run Studio's Luau analysis/type checking and manually inspect all generated code.

Source: https://create.roblox.com/docs/scripting/security/security-tactics
