# The rule comes from the default branch, with no exception

> Layer: Requirements
> Context ticket: 232

afkv2 reads the Ready rule from the default branch of the repository that takes the change, not from the branch of the change. So an old branch follows the current rule, and an agent cannot weaken the rule in its own change. A change that repairs the rule or renames a job meets the old rule, and the developer marks it Ready by hand.

## Considered Options

- Read the rule from the branch of the change. Rejected by the developer in q-policy, because an agent could change its own rule.
- An automatic exception for a change that repairs the rule. Rejected by the developer in q-broken, because an agent could use it to get around the rule.
