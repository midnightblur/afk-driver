# Integrations

An integration is a module outside the service under change that depends on a process the change alters. It calls an endpoint of the service, uses one of its client classes, enums or events, or reads its data. An integration expects the same behavior after the change, or a mitigation that its owner can act on.

## Find them

Search the whole repository, and each repository that the ticket or the ownership config names, outside the service under change:

- each endpoint path the change touches, and each URL constant that builds it;
- each client class, enum and constant the service publishes, by name;
- each event and message the service publishes or consumes, by name;
- each table or view of the service that another module reads.

Read each hit far enough to learn what the caller does with the answer: which value it reads as success, which state it expects next, which call it makes after this one. A compile check and a path check prove the call still links, not that the caller still behaves.

## The record

1 record per integration:

| Field | Holds |
|-------|-------|
| Consumer | the module, by a short name; detail after a `:`. Later phases name it by that short name |
| Uses | the endpoint, client class, enum, event or data it uses |
| Found by | the search that found it |
| Assumes | what the caller reads from the answer or the event, and what it does next |
| Change it sees | `none`, `none: <why>`, or what it sees differently after the change |
| Keep smooth | `unchanged`, the old behavior the change keeps for it, or the mitigation and who acts on it |

A change with no integration states the search it ran: `none (searched: <what you searched>)`.

## Each phase

- Requirements: the record at the level of behavior. An integration that sees a change gets a requirement: the old behavior kept for it, or a mitigation its owner accepts.
- Design: the record with the mechanism of Keep smooth, in the SDD.
- Verification: each integration that sees a change gets a live row at the API level or higher that runs the caller's own sequence of calls and checks what the caller reads. A contract row alone does not cover it.
