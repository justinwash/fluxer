# Cyberhunks fork of Fluxer

This is the Fluxer that runs chat.cyberhunks.space: upstream Fluxer
([fluxerapp/fluxer](https://github.com/fluxerapp/fluxer)) with our own changes on top. Nothing here is sent upstream.

## How the branches work

- **`cyberhunks`** is the branch we run. It is always one upstream release tag (`fluxer-release@<version>`) plus our
  commits on top. Every change of ours is a commit on this branch.
- **`main`** is upstream's branch as it was when the fork was made. We don't use it.
- To see everything we've changed: `git log --oneline $(git describe --tags --abbrev=0 --match 'fluxer-release@*')..cyberhunks`

## One-time setup of a clone

```sh
git clone https://github.com/justinwash/fluxer.git && cd fluxer
git switch cyberhunks
git remote add upstream https://github.com/fluxerapp/fluxer.git
git config remote.upstream.tagOpt --no-tags
git config --add remote.upstream.fetch '+refs/tags/fluxer-release@*:refs/tags/fluxer-release@*'
git config rerere.enabled true      # remember how each conflict was fixed and reuse it next time
git config rerere.autoupdate true
git fetch upstream
```

## Pulling in a new upstream release

Upstream ships several releases a day. Pick one when a feature or fix we want lands, or about weekly.

```sh
git fetch upstream
git tag -l 'fluxer-release@*' --sort=-v:refname | head        # newest releases
old=$(git describe --tags --abbrev=0 --match 'fluxer-release@*' cyberhunks)
git rebase --onto fluxer-release@<new version> "$old" cyberhunks
git push --force-with-lease origin cyberhunks
```

The rebase replays our commits on top of the new release. If upstream changed the same lines as one of ours, git
stops at that commit: fix the files, `git add` them, `git rebase --continue`. With rerere on, git reapplies that fix
by itself the next time the same conflict comes up.

Before the push, `git range-diff "$old"..ORIG_HEAD fluxer-release@<new version>..cyberhunks` shows how each of our
commits changed in the move, which is the quickest check that nothing of ours got lost.

## Building a release

Actions tab → **cyberhunks release** → Run workflow (or `gh workflow run cyberhunks-release.yaml --ref cyberhunks`),
then approve it when it asks (the `release` environment).

It builds the same native Linux tarball upstream ships, from this branch, and publishes it as a GitHub release named
`cyberhunks@<version>` together with a rexctl built with the same version (rexctl updates itself first and refuses a
binary whose version doesn't match) and `rexctl-release.json`, the file rexctl reads to find a release. Our version is
the upstream version with the last number raised by how many commits we carry (Fluxer 2026.1210.62823 plus 3
commits is 2026.1210.62826), so rexctl treats it as newer than the release it's built on and older than upstream's
next one. A build takes about 25 minutes, after the compatibility check below passes.

## Compatibility check: nobody gets left behind

Not everyone runs our newest build: Mac users keep the official Fluxer app, desktop apps update when they restart,
and a rollback puts the previous release back on the same database. So every push to `cyberhunks`, and every release
build before it starts, runs **cyberhunks compatibility** (`.github/workflows/cyberhunks-compat.yaml`), which looks at
what our commits changed compared with the upstream release we build on:

- **REST API:** it regenerates the API description from our code and compares it with upstream's using oasdiff.
  Removing or renaming an endpoint or field, changing a type, or adding a required parameter fails. New endpoints and
  optional fields pass.
- **Database:** it compares `tools/dev/cassandra_target_schema.json`. Removing a table, column, type or field, or
  changing a column type or primary key fails. New tables and columns pass.
- **Parts with nothing to compare against** (the gateway, the Postgres store, the protobuf messages): any commit of
  ours that touches them needs a line in its message saying why older clients keep working:
  `Compat-reviewed: only adds an optional field to READY`
- **Upstream's own typecheck and tests**, run on our branch.

If a break really is needed, add `Compat-break: <why, and what happens to older clients>` to the commit's message and
the check lets it through, printing it in the build log. Run it locally with
`python3 tools/cyberhunks/compat_check.py --skip-api` (the API part needs `pnpm openapi:generate` and oasdiff).

## Installing it on the server

```sh
sudo env REXCTL_RELEASE_URL=https://github.com/justinwash/fluxer/releases/latest/download/rexctl-release.json rexctl upgrade
```

rexctl backs up, swaps the release in, and keeps the previous release for `rexctl rollback`. Without
`REXCTL_RELEASE_URL`, `rexctl upgrade` goes back to installing upstream's own releases, and our changes are gone until
the next install of ours.

## Keeping conflicts rare

- Prefer what needs no fork at all: Caddy drop-ins in `/opt/fluxer/caddy.d`, the injected web script
  (`/ext/discord-hub`), bots that use the API. Those never conflict.
- Put our code in new files, under a `cyberhunks` folder or file name where the code allows it. Touch upstream files
  only to call into ours, in as few lines as possible.
- One feature per commit, with a clear message. Fix a feature by amending its commit
  (`git commit --fixup <sha>` then `git rebase -i --autosquash`) rather than stacking fixes, so the list stays short.
- Don't reformat or reorder upstream code; it turns into conflicts at every update.

## Working together

The repository is Justin's (owner and admin). Collaborators are invited with write access, which lets them push
branches, open and review pull requests and start workflows, but not change settings, secrets or protections.

- **`cyberhunks` is protected** (ruleset "protect cyberhunks"): changes come in through a pull request with one
  approval from someone other than the last person to push, the three compatibility checks have to pass, and merges
  are rebase or squash only, so the branch stays a straight line of our commits. Nobody but the admin can push to it
  directly, force-push it or delete it.
- **Pulling in upstream is admin-only**, because the rebase needs a force-push. Collaborators can prepare one on a
  branch (`git rebase --onto` as above, pushed as `update-<version>`) for the admin to check with `git range-diff` and
  push.
- **Releases need approval.** The release build runs in the `release` environment and waits until one of its
  reviewers approves it in the Actions tab. Add trusted collaborators as reviewers there so releases don't wait for
  one person.
- **Installing a release** happens on the server, with each person's own server login.

## Licence

Fluxer is AGPL-3.0. Anyone using our server is entitled to the source we run, which this public fork provides. Keep
it public and keep the release tags, so every build we run can be traced to its commit.
