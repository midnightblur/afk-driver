# PRD: approval rules

The head of desk sets up who approves a request, in place of the fixed rule of today.

## Story 1: Hana sets up a rule

- AC-001: On the new page Approval rules, Hana makes a rule for 1 kind of request (tool loan or room booking), with 1 or 2 approval steps. Each step names a role.
- AC-002: Hana saves a rule as a draft and changes it later.
- AC-003: Hana activates a rule. The earlier rule of the same kind retires.
- AC-004: The page refuses a rule with no step, and says "Add a step".
- AC-005: The list shows each rule with its kind, its status and its date.
- AC-006: A user who is not an admin does not see the page.

## Story 2: requests follow the active rule

- AC-007: A request follows the active rule of its kind.
