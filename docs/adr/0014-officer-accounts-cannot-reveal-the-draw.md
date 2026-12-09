# 0014. An officer's account cannot also reveal or shape the draw

- Status: accepted
- Date: 2026-12-09

## Context

ADR 0013 hides the random draw from officers: the officer view shows the outcome and the reasons,
never the baseline, the draw or a reason's recommendation. It accepted two exposures. One, the
inference from an outcome stricter than its reasons, cannot be closed without hiding the outcome,
and stays accepted. The other was an officer who also holds a role that reads what the officer
view leaves out. ADR 0013 left that to account separation, advised in the operators' checklist,
on the grounds that those roles need these reads.

Advice is not enough. One misconfigured account undoes the officer view, and nothing tells the
operator. A security review also showed that reading is not the only way in. An account with
`integrator` and `verifier` was an exact oracle on the draw. `POST /v1/decisions` returned the
officer view of a declaration the caller made up, and one that no rule fires on was controlled
with no reason exactly when the draw selected its id (40 ids out of 40). The draw depends only on
the declaration id, so lodging a clean version 2 of a real declaration revealed whether the real
one was a random check (12 out of 12).

The roles need what they hold. What code can do is refuse to let one account hold both.

## Decision

A token whose roles grant `decisions:instruct` together with any permission that reveals or
shapes the draw is refused on every route with `403 role_conflict`. This applies to a development
token, the identity provider's token and a token delegated to an assistant.

The set is `REVEALS_OR_SHAPES_THE_DRAW` in `src/portorium/auth/permissions.py`. It holds every
permission whose route returns rule or policy content, the full view of a decision, the audit
log, verification, or a decision for a declaration the caller chose:

| Permission | Why |
|---|---|
| `decisions:create` | The caller gets its view of the decision for any declaration it submits. One no rule fires on is controlled exactly when the draw selects its id, and a new version of a real declaration has the real one's draw |
| `decisions:inspect` | The full view holds the draw itself. The officer view takes precedence on decision routes, but a route that checks only `decisions:inspect` would show it |
| `decisions:verify` | Verification replays a decision, draw included, and reports the stored values that differ |
| `rules:read`, `rules:write`, `rules:approve`, `rules:pause` | Each returns rule versions, and a reason's rule version gives its recommendation, so an outcome above it was raised by the draw |
| `policies:read`, `policies:write`, `policies:approve` | Each returns a policy, which sets the random outcome and the sampling rates |
| `audit:read` | A decision's audit entry records its baseline |

The other permissions are left to officers: reading decisions (in the officer view), plugins,
inspections, reports, the finding taxonomy and the deployment settings, and managing plugins, the
taxonomy and the settings. None of them returns any of the above. A test requires every
permission to be on one side or the other, so a permission added later has to be placed.

- **On permissions, not role names.** A role added later is judged by what it grants.
- **Refused, not trimmed.** No role is dropped from a token. The account would otherwise keep
  working while being wrong, and the operator would not learn it.
- **Only after the token verifies.** A token that does not verify is a 401 and discloses nothing
  about its roles.
- **Said plainly.** The response names the roles and the permissions in conflict, never the
  token. The access log records the refusal in one warning, with the subject the token verified
  as, the roles and the permissions.
- **Not minted.** `portorium dev-token` refuses such a role set with the same message.
- **Defence in depth stays.** The officer view still takes precedence on decision routes, and the
  intelligence list still refuses anyone holding `decisions:instruct`.

With today's roles, `verifier` cannot be combined with any other role: `integrator` grants
`decisions:create`, and `rule_author`, `rule_approver`, `risk_admin` and `auditor` grant
`decisions:inspect` and read rules and policies. Every pair without `verifier` may be combined.

## Consequences

- An account that combines `verifier` with any other role stops working at the upgrade, on every
  route, its other role's work included. Operators split such accounts in the identity provider
  before upgrading.
- The officer view can no longer be undone by one account. A person who holds two accounts, an
  officer's and another, can still put together what each reads; that is for the
  administration's staffing, not for code.
- An integrator on its own still learns the outcome of what it submits, and for a declaration
  nothing else raises, that outcome follows the draw. Connector accounts are machine accounts:
  the operators' checklist keeps them to the `integrator` role, out of officers' hands.
- The inference from an outcome stricter than its reasons stays accepted (ADR 0013).

## Alternatives considered

- **Account separation as advice only,** as ADR 0013 first had it. One misconfigured account
  undoes the officer view, and nothing tells the operator.
- **Dropping one of the roles** from a token that holds both. The account keeps working while
  being wrong, the operator does not learn it, and which role to drop is a guess.
- **A configuration switch** to allow combined accounts in small deployments. It would make the
  guarantee a deployment choice, and every statistic measured against the control group would
  depend on a setting that the people being measured may be able to influence. A small
  administration can give the same person two accounts, which leaves a trace of which one was
  used.
- **Only the reads** (`rules:read`, `policies:read`, `audit:read`, `decisions:verify`), as first
  written. Deciding a made-up declaration, and changing a rule or a policy, return the same
  information.
