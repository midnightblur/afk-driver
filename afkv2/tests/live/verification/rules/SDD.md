# SDD: approval rules

## §4 States

A rule: draft -> active -> retired. A request: draft -> submitted -> (step 1 -> step 2) -> approved. A refusal or a recall puts it back to draft.

## §8 Modules

| Module | Purpose | Public interface |
|--------|---------|------------------|
| app/rules.py | stores the rules, with their steps | `active_rule(kind)` |
| app/rules_page.py | the page Approval rules | `GET /rules`, `POST /rules`, `POST /rules/<id>/activate` |
| app/approval.py | reads the active rule in place of the fixed table | `may(session, action, request)` |

## §14 Seams

| Seam | Existing contract | Planned change | Impacted flows | Verdict |
|------|-------------------|----------------|----------------|---------|
| app/approval.py `may` | a fixed role per action | the roles of the active rule | approval | extends |

Integrations: None (searched: the whole repository).
