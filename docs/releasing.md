# Releasing a version

```bash
git checkout main && git pull
git tag v1.0.0 && git push origin v1.0.0
```

The tag starts the **Release** workflow, which:

1. runs every check that a pull request runs,
2. builds images for Intel/AMD and ARM, and publishes them as
   `ghcr.io/slok9931/openanalyst-backend` and `-frontend`,
3. drafts a release on GitHub, with the text of `docs/releases/<tag>.md` if there is one. Read it and
   press **Publish**,
4. updates the server, if one is set up below.

A trial version such as `v1.0.0-rc1` is published, but does not become `latest` and does not reach the
server.

The first time, GitHub keeps both images private. Open each one under **Packages → Package settings**
and make it public, or the server cannot fetch it.

## Updating a server from GitHub

The server needs the app in `/opt/openanalyst` (see [Deploy on Oracle Cloud](deploy-oracle.md)). Under
**Settings → Secrets and variables → Actions** add:

| Kind | Name | Value |
|---|---|---|
| Variable | `DEPLOY_HOST` | The server's address |
| Variable | `DEPLOY_USER` | The user to sign in as. `ubuntu` if you leave it out |
| Secret | `DEPLOY_SSH_KEY` | A private key made for this only |
| Secret | `DEPLOY_KNOWN_HOSTS` | The output of `ssh-keyscan <address>`, checked against the server |

Without `DEPLOY_HOST` this step is skipped. To approve each update by hand, add reviewers to the
`production` environment.

## Updating by hand

```bash
sudo /opt/openanalyst/deploy/update.sh v1.0.0
```

It makes a backup, fetches the images and waits until the app answers. If it does not, the version
before comes back. The database is not taken back: use `deploy/restore.sh` if the older version cannot
read it.

## The documentation site

Every pull request builds the site from `docs/` and fails on a broken link. To publish it, choose
**GitHub Actions** under **Settings → Pages → Source**, and add the Actions variable `PUBLISH_DOCS` with
the value `true`. From then on it is updated with every change on `main`.

To see it on your computer: `pip install -r docs/requirements.txt && mkdocs serve`.
