---
name: explain
description: /afkv2:explain — hands a topic to an explainer agent in its own herdr pane beside this one, with the context of this conversation. The explainer talks with the developer directly, in plain terms and in detail, with worked examples and pages by /afkv2:visualize, while this session goes on with its work. Use to have a question, a concept, a change, a decision or a piece of code explained.
disable-model-invocation: true
---

# /afkv2:explain

The human names a topic: a question, a concept, a change, a decision or a piece of code. With no topic, ask for it in chat and stop.

The explainer is an agent of the same harness in its own pane beside this one. It talks with the human directly, so a long talk on the topic never blocks this session. Use the [herdr playbook](../herdr-playbook/SKILL.md) for each pane command.

## Steps

1. **Gather the context.** Write the brief to a file outside the repository: the human's exact question; the facts and decisions of this conversation that bear on it; the paths of the files, specs, tickets or changes it concerns; the human's level as this conversation shows it. Done when a reader with no part in this conversation can answer from the brief alone.
2. **Start the explainer.** Open 1 pane beside this one, start the agent there (H-4), and send it the brief path with these instructions (H-5):
   - You talk with the human directly in this pane. The session that started you is not in the talk.
   - Read every source the brief names. Verify each claim against a source. Mark each inference as an inference.
   - Explain in plain terms, in great detail: the whole picture first, then each part, each term defined at its first use. Add worked examples where they make a point concrete.
   - When a diagram, a flow or a side-by-side view explains better than text, write a page document by `/afkv2:visualize` and show it as an ad-hoc page by `/afkv2:use-lavish`.
   - Answer each follow-up of the human until the human ends the talk.

   Done when the agent works on the brief (H-6).
3. **Hand over.** Tell the human the pane name, and go back to the earlier work. This session never waits for the explainer and never relays its talk. The pane stays open until the human closes it or asks you to close it (H-8).

## Outside herdr

When a check of H-9 fails, open no pane. Write the brief as in step 1, with the instructions of step 2 at its top. Tell the human the reason and the brief path, to start a new agent session in another terminal and give it the brief.
