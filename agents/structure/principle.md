Rules are kept apart from IO, and modules apart from each other.

- **A module** owns one business capability (`rooms`, `billing`), named for what it is about and not for a technology or a layer. It
  holds the rules: what is allowed, what happens next, what the new state is. It can be tested in memory, without a network or a database.
- **A module does no IO** and doesn't read the clock, randomness, ids or the environment. It declares what it needs as ports, in its own
  terms, and gets them passed in.
- **Adapters** implement ports with a real database, API, queue or socket. They translate, and hold no rules. That includes the
  database's own code: a stored procedure or a Redis script may save or lock, but doesn't decide. When an update must be atomic, the module works out the
  new state and the adapter saves it only if nothing changed in between, or the module is asked again.
- **HTTP handlers, socket handlers and screens** translate too: they turn a message into a call on a module, and the result into a reply.
- **One place wires it together**: it creates the adapters and passes them to the modules.
- **Modules never import each other**, and there is no `shared`, `common` or `utils` folder. When one needs something from another, it declares
  a port, and the wiring connects them.
- **No more modules than there are capabilities.** A small program usually has one or two.
