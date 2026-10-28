# Offline Roblox / Luau notes

## Client and server
The server is authoritative for currency, health, inventory, permissions, rewards, and persistent data. A LocalScript is for player input, interface, and presentation. A client request is untrusted. Validate types, ranges, ownership, distance, current state, and rate on the server. Use RemoteEvents for asynchronous communication. ReplicatedStorage contents are visible to clients; never store secrets there.

## Script placement
Server Scripts belong in server-running containers such as ServerScriptService or Workspace. LocalScripts run only in supported client containers such as StarterPlayerScripts, StarterCharacterScripts, StarterGui, and some Tool contexts. ModuleScripts return a value and execute when required. Replicated modules are visible to clients.

## Common errors
"attempt to index nil" means an expected reference is nil: check spelling, object path, creation timing, and parent. WaitForChild helps with replication timing but can wait indefinitely if the object is never created. "attempt to call a nil value" often indicates a typo, wrong object, or bad require result. "infinite yield possible" means a WaitForChild name was not found in the expected time.

## Data persistence
Use DataStoreService on the server. Handle requests with pcall, validate values, expect throttling and failures, and avoid saving every frame. Test persistence in an appropriate test experience. Use UpdateAsync carefully for concurrent writes.

## Luau style
Prefer task.wait, task.delay, and task.spawn over deprecated wait/spawn. Prefer events over polling. Check types and object classes before accessing properties. Clean up per-player state on PlayerRemoving.

## Testing
Use Studio's server plus multiple local clients. Check server and client output separately. Test malformed remotes, spam, respawns, missing instances, and edge cases. Never assume code was tested merely because it was generated.
