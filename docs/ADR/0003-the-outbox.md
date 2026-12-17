# ADR 0003: Files the agent leaves for the operator

**Decision.** The agent writes to `<app storage>/media/outbox/`. `/studio/console/files/` lists it,
newest first, and serves each file as a download: operator only, `nosniff`, `no-store`. Paths are
resolved and must stay inside the outbox. Uploads from the operator are a separate folder the agent can
read and not write.
