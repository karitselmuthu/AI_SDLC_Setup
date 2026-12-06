STEP 3: Select test coverage proportionate to the risk. Levels and types to choose from: unit, component, integration, API/contract, end-to-end, regression, exploratory, accessibility, security, performance, resilience, data validation. Write:
## Status
## Test approach
Table: AC id | Level or type | Why this level | Priority from the risk plan. Every AC id appears; a High-risk AC gets at least two levels or types and the reason. If the change spans several stacks, select checks for each stack and its interfaces, not only the main language.
## Coverage gaps
What will not be covered and why (missing environment, threshold, data). "None" only if true.
When the scope or the risk plan involves one of these areas, the Test approach must say so in words a reviewer would look for: an API or endpoints (expected responses, error handling, contract compatibility, authentication, affected consumers); roles, permissions or access control (allowed and denied access for each role, including a direct access attempt); a database migration (success, data preservation, compatibility, rollback or recovery).
