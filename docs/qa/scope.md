STEP 1: Review requirements and change scope. Read the ticket, the approved design or pull request, and the quality standards in the repository. Write:
## Status (Draft, pending review by the QA lead and a developer)
## Requirements-to-test map
Table: AC id (or UC id) | Criterion (verbatim) | Testable? | Notes. One row for EVERY acceptance criterion id (AC1, AC2 ...) in the ticket.
If the document you were given is a use-case audit and not a ticket, there are no acceptance criteria: use one row per use case (UC1, UC2 ...) in the AC id column, quote the use case, and add an Open question for each use case saying the expected result is unknown (Assumption: it behaves as the README and code describe). Every row of the Open questions table, including those about the repository itself, must have a last column that starts with `Assumption:`. Never invent expected results.
## Open questions
Table: ID | Ambiguity, missing criterion, dependency or testability issue | Who should answer (the oracle for the expected result) | Assumption if unanswered. Never invent expected behaviour: ask, or record the Assumption.
## In scope
## Out of scope
