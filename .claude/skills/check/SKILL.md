---
name: check
description: Run the independent checker on a file or a whole project.
argument-hint: <SLUG or file>
disable-model-invocation: true
model: opus
---
# /check $ARGUMENTS

Send only inputs + outputs (never the authoring reasoning) to the checker subagent. Save each review as <name>_checker_review.md next to the file and summarise AGREE/DISAGREE/CHECK.

All outputs DRAFT-stamped with an Assumptions section; write only inside projects/<SLUG>/.
