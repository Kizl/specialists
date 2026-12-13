---
name: module-boundaries
paths: ["**/modules/**"]
---
Modules never know about each other. The file's path is in the heading above the diff: in
`src/modules/billing/charge.ts` the module is `billing`. Resolve relative imports from that path.

1. `no-cross-module-import`: a file in one module must not import from another module, not even a type. In
   `src/modules/billing/`, `../accounts/index.js` is another module. The module declares its own port in its own
   terms, and the integration layer adapts the other module to it.
   Example: `import type { CustomerDirectory } from "./ports.js"`.
2. `no-outward-import`: a module must not import from `adapters/` or `integration/`. They depend on modules, never
   the other way round.
3. `no-shared-module`: a module must not import from a `shared/`, `common/` or `utils/` folder outside itself. Each
   module defines the types it needs, and duplication is acceptable.

These are not violations: imports from the same module (`./ports.js`, or `../ports.js` from a subfolder of the
module); packages and the standard library, which this rule does not cover.
