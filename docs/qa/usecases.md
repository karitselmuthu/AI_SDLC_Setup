STEP 0 (optional): Use-case audit of a repository. Read the README, the docs, the tests and the code entry points of the repository, and find the use cases it claims or implements: a use case is something a user or another system can do with it (a capability or a workflow), not a function or a file. Write:
## Status (Draft, pending review by the QA lead and a developer)
## Use cases
Table with exactly these columns: ID | Use case | Source | Code | Tests | Status
- ID: UC1, UC2 ... in the order you list them.
- Use case: one short sentence, in the user's terms.
- Source: where the repository says it, as `path:line "verbatim quote"` (the quote must be on or within two lines of that line). Several sources are separated by `; `. Write `none` if only the code shows it.
- Code: where it is implemented, as `path#symbol` (a file path, then the function, class or route name that really appears in that file). Several are separated by `; `. Write `none` if you could not find it.
- Tests: the tests that exercise it, as `path::test_name`. Several are separated by `; `. Write `none` if you found none.
- Status: exactly one of `Implemented and tested`, `Implemented, no test found`, `Documented, no code found`, `Code only, undocumented`. Code recomputes it from the citations that check out, so a wrong status or a citation that does not exist is sent back to you.
Only list what you can cite. A use case you cannot cite is a question, not a row.
## Open questions
Table: ID | What is unclear (a feature the README implies but nothing shows, a role or state that is not described) | Who should answer | Assumption if unanswered.
## Limitations
What you did not read or could not judge (files skipped, generated code, services the repository calls but does not contain). "None" only if true. Never claim a use case works: you read the repository, you did not run it.
