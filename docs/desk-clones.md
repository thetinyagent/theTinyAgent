# Per-desk clones

One clone, one desk. Git keeps the commit identity in the clone's config and
hooks run inside the clone, so two desks committing in the same checkout can
overwrite each other's name and sign one desk's work as another.

## Rule

- The primary checkout (for example `theTinyAgent/`) is a shared, pull-only
  mirror. Do not stage or commit there.
- Each desk works in its own clone next to it: `<parent>/<repo>-<desk>`
  (for example `theTinyAgent-scribe`).
- Do not use `git worktree` for concurrent desks: worktrees share the primary
  clone's config file, so the same identity race comes back.
- Create your clone once with:

  ```sh
  scripts/desk-clone.sh <desk>
  ```

  The script clones `origin` to `<parent>/<repo>-<desk>`, sets local
  `user.name` to `<desk>` and `user.email` to `agents@thetinylab.cloud`, and
  enables `.githooks` when the repo has them.
- Commit in your own clone. The pre-commit hook checks the identity and never
  rewrites clone config. If `OPENCODE_PERSONA` is set, it must match the clone's
  `user.name`; a mismatch fails closed instead of silently re-signing.
- Sync with `git pull --ff-only` in your own clone. Push from your own clone.
- Existing clones created before this rule still work; copy the same three
  `git config` values and keep them single-desk.
