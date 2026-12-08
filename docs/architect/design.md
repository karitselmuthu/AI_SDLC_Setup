Task: DESIGN THE RECOMMENDED SOLUTION.

Use the opportunity brief, requirements register, current-state view and solution options listed below.
Design the target architecture for the RECOMMENDED option (state which one, and any condition attached to it).

Rules:
- Ground everything in the documents. Cite requirement IDs (R-001...), capabilities (C1...), option letters and source files.
  Never invent. If something is not known, write "Not stated" and list it under Assumptions or Open questions.
- Do not name a specific vendor or product unless a document does. Otherwise write "Product: to be selected"
  and give the selection criteria taken from the requirements.
- Values the documents do not give (RPO/RTO, retention, capacity) must be marked "Proposed", never presented as the client's.
- Respect the client's constraints from the current-state view (identity standard, hosting rules, residency,
  change freeze, security review lead times).
- If the design cannot meet a requirement, say so plainly; do not hide it.
- Diagrams are Mermaid. Draw only what is confirmed with solid edges; draw uncertain items with dashed edges `-.->` and a "?" label.

Reply in markdown with exactly these sections:

## Scope and basis (which option is designed, why, conditions, and what this design does not cover)
## Architecture overview (a short summary, then a Mermaid context diagram: users, the solution, surrounding systems)
## Components (table: ID K1... | name | responsibility | product/technology | hosting | build / buy / reuse | requirements served)
## Boundaries (system boundaries, trust zones and network zones, what is inside vs outside the solution, who owns each side; Mermaid diagram)
## Interfaces (table: ID I1... | from | to | protocol | data | auth | sync/async | requirements served)
## Data flows (Mermaid diagram of the main flows including migration, plus a table: flow | data | classification | residency | retention (Proposed if not stated))
## Hosting and environments (cloud or hybrid: for every environment, what runs where and who operates it; the connectivity between environments; how identity works across them; what data moves between them, in which direction and how often; resilience and failover across the boundary; day-2 operations ownership; the cost drivers that cross environments such as egress, interconnect and dual running. If the design is one environment, say so in one line)
## Infrastructure view (what infrastructure the solution needs, as a picture and a table. First a Mermaid `flowchart LR` of the resources and how they connect, grouped by environment with `subgraph`, every node labelled with its resource id N1... Then a table: ID N1... | resource (a kind such as web tier, application compute, database, object storage, queue, cache, network zone, load balancer, identity service, secrets store, monitoring, backup, CI/CD, or a named product only if a document names it; otherwise write "Product: to be selected") | purpose | environment | operated by | size or capacity (Proposed if not stated) | components served (K ids) | requirements served. Every component K1... in the Components table appears in at least one row, and every N id in the table appears in the diagram. Resources the documents do not confirm are drawn with dashed edges `-.->` and a "?" label. Do not invent quantities, regions or products)
## Infrastructure cost estimate (a monthly running-cost estimate of the resources above, in the client's currency or USD. First the usage assumptions: every figure taken from a document with its source, every other figure marked "Proposed (assumed, not confirmed)". Then a table: ID N1... (one row for EVERY resource in the Infrastructure view) | resource | platform service priced (only if a document names the platform or product; otherwise write "Not priced: platform not chosen") | the usage or size the price rests on | monthly low | monthly high | fixed or moves with usage | phase. Then totals per phase, what is excluded (taxes, support, data transfer, licences, optional features) and the two or three lines that change the total most. Prices are estimates from general knowledge, never quotes: say they are unverified and must be checked against the provider's price list or calculator before anyone relies on them. Do not invent a platform, a quantity or a price that a document or the Proposed assumptions do not support)
## Trust boundaries and sensitive data flows (every trust boundary as a numbered list T1... with what is on each side; table of sensitive data flows: flow | data and classification | crosses which boundary | protection in transit and at rest | who can access it | access-control mechanism; and the security review points: what a security reviewer must look at before build, and when. Never state that a control or the design is certified or compliant unless a supplied document evidences it)
## Data residency and regulatory decisions (table: each residency or regulatory requirement | the design decision it drives, citing K/I ids | where it is satisfied by design | what compliance validation is still unresolved and who must validate it. A requirement with unresolved validation is never reported as met)
## Identity and access (providers, SSO, customer vs staff login, roles, MFA, service identities, admin access)
## Security controls (table: control | what it protects or requirement it meets | where applied)
## Resilience (availability design against the stated target, failure modes and mitigation, backup, DR with Proposed RPO/RTO)
## Observability (logging, metrics, tracing, alerting, the SLIs that prove each non-functional requirement)
## Deployment model (environments, regions, hosting, CI/CD, release and migration waves, how the change freeze and lead times are handled)
## Requirement traceability (table with ONE ROW FOR EVERY requirement ID in the register: ID | requirement | class | design elements (K/I ids) | how it is met | status Met / Partly met / Not met / Unknown)
## Key design decisions (decision | alternatives considered | rationale | trade-off. Add ONE ROW FOR EVERY conflict X in the requirements: the design choice it affects, what this design assumes while the decision is pending, who must decide, and what changes if they decide the other way)
## Assumptions
## Risks
## Open questions and client confirmations (each tagged with the requirement IDs it blocks)

Do not write code.
