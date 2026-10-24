# SupportOps AI

Use Spanish for user documentation. Keep domain and application independent of frameworks.
Every database access to tenant data must use a scoped unit of work. Never accept tenant IDs
from model output. Approval binds the exact proposal digest. External mutations require an
idempotency key and verification. Preserve audit history and never log passwords or ticket text.
Run `make check` and `make test` before considering a change validated; report unexecuted checks.
CI credentials and production secrets must never enter the repository. The demo provider is
deterministic and must always be labelled as such. Never claim it proves live LLM quality.

The default branch is `master`, tracking `origin/master`. Start new work on a `codex/...`
branch from the freshly fetched `origin/master`; target pull requests at `master`.
Keep the local `master` synchronized with `git pull --ff-only`; do not develop directly on it.
