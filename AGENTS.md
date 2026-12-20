# Vedur integration agent instructions

- Read [CONTRIBUTING.md](CONTRIBUTING.md) and the relevant [API evidence](research/README.md). Preserve accuracy and production safeguards.
- Use production-facing wording. Keep “pilot”, “test” and “development” out of user-visible names, forms and messages. Document limits here; do not rename registry IDs for wording.
- Keep credentials, private HA configuration and bulk archives out of Git. Save reproducible references and only the public excerpts tests need.

## Record progress in Git

| Do | Boundary |
| --- | --- |
| Check the change, review the staged diff, then commit a reviewable increment locally. | Stage explicit paths. Do not amend, reset or squash history unless asked. |
| Update the [user guide](docs/usage.md) for behavior changes and the API evidence for source decisions. | No extra operational manual or diary. |
| If work stops unfinished, commit a labelled checkpoint with what remains or failed. | Local progress commits are authorized; pushing, merging, releases and HA deployment need explicit authorization. |
