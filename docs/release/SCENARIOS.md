# Release agent: deployment scenarios on cloud platforms

What a release looks like on each platform, how the Release agent can cover it, and how far each one is proven. This is a map for deciding what to build; it is not a claim that the app deploys to all of these.

Command status: **verified** means checked against the current CLI documentation while writing this file. **standard** means a long-standing command I did not re-check; confirm it against the CLI version you use before putting it in a plan.

## 1. The five support levels

| Level | Meaning | Today |
|---|---|---|
| L0 | The release request supplies the deploy, health and rollback commands. The model copies them into the plan. Code checks the plan's shape and the Release Manager approves the exact list. | Every platform |
| L1 | A small **deployment profile** (JSON) written by the release owner. Code generates the commands from it; the model never writes them. | AWS Lambda, local Docker container |
| L2 | L1 plus a **dry run**: the exact commands and the pre-flight checks are shown before anyone authorizes anything. | Any release with an approved plan (the preview is generic) |
| L3 | Rehearsed against an emulator or a throwaway environment. | Local Docker container (real Docker); LocalStack not yet |
| L4 | Proven once in a real staging account. | Nothing yet |

The AWS Lambda profile was only ever tested with a fake CLI, so it is L1 and L2 but not L3.

## 2. Platforms

"Release unit" is what is promoted; "Release target kind" is the checklist the Release agent already applies to the plan (`agents/release/adapters.py`).

| Platform | Release unit | Release target kind | Health signal | Rollback | Local rehearsal |
|---|---|---|---|---|---|
| **AWS ECS / Fargate** | Task definition revision pointing at an image digest | Containers and orchestration; Cloud application services | `aws ecs wait services-stable` (**verified**), target group health, a smoke request | ECS deployment circuit breaker with rollback to the last completed deployment, rolling updates only (**verified**); or update the service to the previous task definition | LocalStack ECS is partial; local Docker is the closest real rehearsal |
| **AWS Lambda** | Function version behind an alias | Serverless | Alias points at the new version, last update status, CloudWatch alarm, smoke invoke | Move the alias back to the previous version | LocalStack Lambda |
| **AWS EKS / any Kubernetes** | Deployment image | Containers and orchestration | `kubectl rollout status` (**standard**) | `kubectl rollout undo` (**standard**) | kind or minikube (not set up) |
| **AWS App Runner, Elastic Beanstalk** | Image or application version | Cloud application services | Service health status | Redeploy the previous version | None |
| **AWS S3 + CloudFront (static sites)** | Object prefix or build folder | Web and mobile applications | A smoke request through the CDN | Re-point or re-sync the previous build; CDN invalidation | LocalStack S3 |
| **Azure Container Apps** | Revision | Containers and orchestration; Cloud application services | Revision provisioning and health state | `az containerapp ingress traffic set --revision-weight ...` to move traffic between revisions (**verified**) | None |
| **Azure App Service** | Package or image, with deployment slots | Cloud application services | Slot health and a smoke request | Swap the slots back (`az webapp deployment slot swap`, **standard**) | None |
| **Azure Functions, AKS** | Function app package; Kubernetes deployment | Serverless; Containers and orchestration | Function health; rollout status | Swap slots; `kubectl rollout undo` | Azurite is storage only |
| **Google Cloud Run** | Revision | Containers and orchestration; Cloud application services | Revision ready, smoke request | `gcloud run services update-traffic SERVICE --to-revisions=REVISION=100` (**verified**) | None |
| **Google GKE, App Engine, Cloud Functions, Compute Engine groups** | Kubernetes deployment; version; function; instance template | Containers and orchestration; Cloud application services; Serverless; Virtual machines | Rollout status; version health | `kubectl rollout undo`; route traffic to the previous version; redeploy the previous template | None |
| **Virtual machines and data centers** | Image or package | Virtual machines and data centers | Host readiness, service check | Restore the previous image or package | None |
| **Local Docker (this app's rehearsal target)** | Local image | Containers and orchestration | A request to the container's health path, the running image tag | Replace the container with the previous image | **The target itself**, through Colima |

## 3. Strategies on each platform

The plan must name one of rolling, canary, blue-green, phased or feature-flagged. Today that is **text the model writes and a person reads**: the code checks that the name is one of the five, not that the commands actually implement it.

| Strategy | What it needs from the platform | Where it is natively available |
|---|---|---|
| Rolling | Replace instances gradually, stop if unhealthy | ECS (circuit breaker, **verified**), Kubernetes, App Service, most managed services |
| Blue-green | Two environments and a traffic switch | ECS (a blue-green strategy value exists in the service's deployment configuration, **verified**), Container Apps revisions (**verified**), App Service slots, Cloud Run revisions |
| Canary | A small traffic share to the new version, then more | Cloud Run `--to-revisions` percentages (**verified**), Container Apps revision weights (**verified**), ECS canary configuration (**verified** in the deployment-configuration structure), Lambda alias weights (**standard**) |
| Phased | Environments or regions in order | Enforced by the Release agent already: the promotion path (for example staging then production) must be promoted in order |
| Feature-flagged | A flag service the code reads | Outside the platform; the plan lists flags, owners and states |

## 4. What stays true on every platform

- **Artifact identity:** a tag can be moved. The release should name an image digest or a package checksum, and provenance should check it before promotion. The Release agent hashes files and (from Phase 1) locally built images; a registry digest in ECR, Artifact Registry or ACR is not verified by the app yet.
- **Account guard:** for AWS the first plan command checks the account and is re-run read-only before the Release Manager is asked. Azure subscriptions and Google projects have no equivalent guard yet.
- **Credentials:** the app never stores or reads credentials. The CLI uses whatever session the machine already has, so the session must be for the approved account.
- **Configuration and secrets:** names and checks only, never values.
- **Database migrations:** listed in the plan; the app does not run or verify them beyond the commands the plan states.
- **Cost, quotas, regions:** not modelled. A rollout can fail on a quota the plan never mentions.
- **Human control:** promotion is never automatic. The Release Manager authorizes the exact command list, the plan hash is recorded, a failed step stops the run, and rollback runs only when the approved plan's threshold is reached or the Release Manager orders it.

## 5. Running the local container scenario

`python scenarios/local_container/setup_scenario.py` (needs a Docker engine, for example `colima start`) builds a sample service as `todo-demo:1.0.0`, a good `1.0.1` and a bad `1.0.2`, in a scratch git repository, and writes a release request and a profile for each release.

| Scenario | What happens | Result so far |
|---|---|---|
| A. Good release | 1.0.1 replaces 1.0.0; both health checks pass | Commands run on a real engine: served `ok 1.0.1` |
| B. Bad release | 1.0.2 starts but `/health` answers 500; the health checks fail; the plan's rollback restores 1.0.1 | Commands run on a real engine: failure seen, then `ok 1.0.1` again |
| C. Refusals | An image replaced after provenance, or an earlier step not approved, refuses the promotion; a dry run says so without doing anything | Tested with a stand-in Docker; not yet run for real |

The Release agent itself (all nine steps, Haiku model, real Docker) has run scenarios A and B end to end for about USD 0.05: A ended PROMOTED, HEALTHY, rollback not required; B was previewed with the dry run, promoted, caught by monitoring after two failed health checks, rolled back by the pre-approved plan and confirmed RECOVERED. Every approval was an operator approval for those two scratch projects, so none is an independent sign-off. The real run found and fixed two problems (see the README): a literal-placeholder monitoring window in the plan prompt, and a rollback verified 0.1 seconds after the restart. A third, a health check that could not hold after a rollback, had been fixed earlier.

What has **not** been done: scenario C for real, any cloud platform, and a second person acting as Release Manager.

## 6. Suggested order of work

1. L1 and L2 for a local Docker container, proven for real (Phase 1 and 2).
2. Strategy-aware checks (a canary or blue-green plan must contain a traffic shift and a rollback of it).
3. A profile and rehearsal for ECS, on LocalStack first.
4. A profile for Cloud Run and for Azure Container Apps, which have the simplest traffic-split rollback.
5. One real staging deployment per cloud, each with its own account guard, only after a person decides.
