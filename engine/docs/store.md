# Where the durable copy lives

The sandbox is wiped without warning, taking /tmp, /downloads and ~/.ssh with it. GitHub cannot
be the durable store for this project: the chronicledesk account policy refuses fine-grained
personal access tokens with any lifetime ("maximum lifetime of 0 days"), and a classic token
would reach every repository the account can write. So the store of record is Google Drive.

## The store
- Folder: "assignment-engine (agent store)"
  https://drive.google.com/drive/folders/1CGYg73OKEc9uq7OOEBKHAkBsOaeKG9gz
- Google account: **msqukn@gmail.com**
- Contents: a git bundle of the whole repo (`assignment-engine-<date>-<time>.bundle`), plus a
  tarball of the working tree when it is worth carrying.

**Caveat, recorded because it is easy to lose:** msqukn@gmail.com is *not* Kareem's default Google
account. His default, kar20945m@gmail.com, is connected to Drive but its connection is revoked. If
the msqukn connection drops, the bundle is unreachable and the project has no copy until someone
reconnects it. Check `tools google-drive list-accounts` at the start of a run and say so loudly if
msqukn is missing or revoked.

## The loop
Start of every run:
1. `tools google-drive list-accounts` - msqukn must be present and not revoked.
2. Find the newest `assignment-engine-*.bundle` in the folder, download it to /downloads.
3. `git clone /downloads/<bundle> /tmp/eng` and continue from there.

At every stage boundary:
1. `git bundle create /tmp/assignment-engine.bundle --all`
2. `tools google-drive upload --account-id msqukn@gmail.com --file-path /tmp/assignment-engine.bundle --parent-id 1CGYg73OKEc9uq7OOEBKHAkBsOaeKG9gz --name "assignment-engine-<date>-<time>.bundle"`

GitHub stays a readable mirror. A deploy key ("instinct drive seed", write access, this repo only)
may exist in a given sandbox; when it does, pushing to GitHub is a convenience, never a dependency.

## Recovery proven
2026-12-14: cloned 75eba41 from the Drive bundle alone, with no GitHub credential present, and
`make.py` parsed. That is the situation that used to lose the project, and it now recovers.
