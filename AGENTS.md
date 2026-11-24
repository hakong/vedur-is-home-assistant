# Vedur rebuild agent instructions

Read `BUILD_PLAN.md` and the latest research review before continuing the rebuild.
Work in bounded increments and preserve the plan's accuracy requirements and
production safeguards.

Use production-facing wording in the integration from the start. Keep labels
such as "pilot", "test" and "development" out of user-visible names, forms and
messages. Record validation and release limitations in the project docs rather
than the UI. Do not rename existing registry identifiers just to clean up wording.

## Record progress in Git

The user explicitly authorizes regular local progress commits for this project.
Do not wait for a separate request to commit each increment.

- Keep source changes, tests, plans and concise research findings in this repository.
- Update `MILESTONES.md` when work-package status changes; keep its table concise.
- Commit after a meaningful, reviewable work package and before handing work back
  to the user. Do not accumulate multiple sessions of uncommitted progress.
- Run checks appropriate to the change and inspect the staged diff. Stage explicit
  paths so unrelated user changes are not accidentally included or reverted.
- If stopping with unfinished work, make a clearly labelled checkpoint commit
  and record what remains incomplete, including failing or unrun checks.
- Keep current conclusions, unresolved questions and the next bounded task in the
  existing plan or research review so another agent can resume accurately. Avoid
  adding a redundant operational manual or diary.
- Preserve existing history. Do not amend, reset or squash earlier work unless
  the user requests it.

Local commits are sufficient. Pushing, merging, publishing releases and deploying
to Home Assistant require authorization for those actions; this standing commit
instruction does not authorize them.

Keep credentials, private HA configuration and bulk collector archives/databases
out of Git. Retain large evidence locally with reproducible references; commit
only the necessary public-response excerpts and their provenance for tests.
