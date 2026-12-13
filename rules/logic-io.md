---
name: logic-io
paths: ["**/modules/**"]
---
Module logic is separate from IO, so every module can be unit-tested in memory with no
network. The file shown is inside a module. Everything that touches the outside world reaches it through a
port (an interface the module declares) that is passed in, usually as `deps` or a constructor parameter.

1. `no-io`: module code must not do IO itself: no network calls, database clients, filesystem access, child
   processes, or constructing an adapter or vendor SDK client. Calling a method on a port that was passed in is
   correct, whatever it is named. Example: `await this.deps.store.save(task)`.
2. `inject-nondeterminism`: module code must not read the clock, randomness, generated ids or the environment
   directly: `Date.now()`, `new Date()` with no argument, `Math.random()`, `randomUUID()`, `process.env`,
   `datetime.now()`, `time.Now()`, `os.environ`. They are passed in. Example: `const now = this.deps.clock.now()`.

These are not violations: pure computation from the standard library (hashing, parsing, path joining, URL
parsing, in-process events); `new Date(value)` and other conversions of a value already in hand; type-only
imports; declaring a port; in-memory fakes in test files.
