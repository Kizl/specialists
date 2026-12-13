---
name: unknown-errors
paths: ["**/*.ts", "**/*.tsx", "**/*.js", "**/*.jsx", "**/*.py", "**/*.go"]
---
Known error cases are handled explicitly, and anything unknown is raised. Code never hides a
case it does not understand.

1. `no-swallowed-error`: a handler that catches every error must not discard it: an empty catch, or one that only
   logs and carries on, or returns a default such as `null`, `[]` or `false`. Quote only the one line that has `catch` or `except`.
   Example: `catch (e) { if (e instanceof NotFound) return undefined; throw e; }`.
2. `no-guessed-default`: when input has a value the code does not recognise, it must raise and not pick a fallback.
   This is about treating an unknown value as if it were a known one, such as an unknown status counted as "paid".
   Example: `default: throw new Error("unknown status: " + status)`.

These are not violations:
- catching one specific, named error and handling it, including by returning a default for that case;
- a handler that rethrows whatever it does not recognise, however the error is typed:
  `catch (e: any) { if (e.code !== "ESRCH") throw e; }`;
- passing the error on in any form: rethrowing, wrapping, rejecting, returning it as a value, or moving to a
  failed state and reporting it to someone;
- a catch that falls through to code that raises: read the lines after the `try` before reporting;
- recording the problem where it will be reported, such as `problems.push(...)`, and then carrying on;
- a result that openly says the input was invalid or unknown, such as `{ invalid: raw }` or `"other"`;
- a documented default for an optional setting or argument that was simply not given, such as `limit ?? 20`;
- a handler whose whole catch body is not visible in the diff: if you cannot see what it does, do not report it.
