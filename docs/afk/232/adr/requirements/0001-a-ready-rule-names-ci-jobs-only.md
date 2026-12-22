# A Ready rule names CI jobs only

> Layer: Requirements
> Context ticket: 232

Each repository has its own process before a change goes Ready, and commits it as a rule that afkv2 follows. The rule names CI jobs only, because the forge holds the result of a job for 1 commit, so everyone can check it. Repositories will rely on this format, so a change to it later costs each of them.

## Considered Options

- CI jobs and local commands. Rejected by the developer in q-what, because the result depends on 1 machine, and a shared file would start commands on every developer's machine.
- CI jobs and written steps. Rejected by the developer in q-what, because afkv2 cannot prove that an agent did a written step.
