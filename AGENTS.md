# Vedur rebuild agent instructions

- Read [BUILD_PLAN.md](BUILD_PLAN.md) and the latest evidence review. Work in bounded increments; preserve accuracy and production safeguards.
- Use production-facing wording. Keep “pilot”, “test” and “development” out of user-visible names, forms and messages. Document limits here; do not rename registry IDs for wording.
- Keep credentials, private HA configuration and bulk archives out of Git. Save reproducible references and only the public excerpts tests need.

## Record progress in Git

| Do | Boundary |
| --- | --- |
| Check the change, review the staged diff, then commit a reviewable increment locally. | Stage explicit paths. Do not amend, reset or squash history unless asked. |
| Update [MILESTONES.md](MILESTONES.md) when status changes. Keep conclusions, open questions and the next task in existing docs. | No extra operational manual or diary. |
| If work stops unfinished, commit a labelled checkpoint with what remains or failed. | Local progress commits are authorized; pushing, merging, releases and HA deployment need explicit authorization. |
