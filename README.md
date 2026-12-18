<!--
Title: Manage Multiple Git Accounts from One CLI
Slug: manage-multiple-git-accounts-from-one-cli
Publisher: Nexyra
-->

# NEXYRA

## Manage Multiple Git Accounts from One CLI

**A practical engineering guide to SSH authentication and automatic Git identity routing**

`GIT` · `SSH` · `LINUX` · `DEVELOPER TOOLING`

### `setup-multiple-accounts.py`
Use this script for the initial setup of multiple GitHub accounts on a single workstation. It generates independent SSH keys, configures automatic repository-owner routing and assigns the correct commit identity to each account.

### `add-github-account.py`
Use this script after the initial setup whenever you need to add another GitHub account. It creates a new isolated identity and extends the existing configuration without modifying or removing previously configured accounts.


---

Managing multiple GitHub accounts should not require switching credentials or changing your commit email every time you change repositories. Configure Git once, then clone, fetch, pull and push using ordinary repository URLs.

This guide includes an interactive setup wizard that asks how many GitHub accounts you manage, creates a new independent SSH key for each account by default, configures automatic repository-owner routing, and sets per-account commit metadata. It also supports migrating an older configuration and reusing existing keys when appropriate.

There is no custom Git wrapper or third-party credential manager. The wizard runs once to configure standard Git and OpenSSH features.

## 01 · How it works

| Repository owner (illustrative) | GitHub login (illustrative) | Generated private key | SSH alias |
|---|---|---|---|
| `example-studio` | `example-developer` | `id_ed25519_example-developer` | `github-owner-example-studio` |
| `example-labs` | `example-engineer` | `id_ed25519_example-engineer` | `github-owner-example-labs` |
| `example-personal` | `example-personal` | `id_ed25519_example-personal` | `github-owner-example-personal` |

All names, emails and organizations used in this guide are examples. Substitute your actual GitHub account details.

A GitHub user authenticates with an SSH key. A GitHub organization owns repositories but is not itself a user login. One user can have access to multiple organizations, so the wizard allows several repository-owner slugs to share a single user account and key. Each owner is assigned to exactly one configured identity.

```mermaid
flowchart LR
    A[Ordinary Git URL] --> B[Owner-specific URL rewrite]
    B --> C[SSH host alias]
    C --> D[Dedicated private key]
    D --> E[GitHub authentication]
    A --> F[Stored remote URL]
    F --> G[Conditional Git include]
    G --> H[Commit name and email]
```

- **URL rewriting:** Git's `url.*.insteadOf` maps a repository owner's SSH or HTTPS URL to a dedicated SSH alias, including during a first clone.
- **SSH authentication:** OpenSSH's `IdentityFile` and `IdentitiesOnly yes` select the private key for that alias.
- **Commit attribution:** Git's `includeIf.hasconfig:remote.*.url` loads the corresponding author name and email. This is separate from the account authenticating to GitHub.

Use lowercase owner slugs consistently; Git's rewrite matching is case-sensitive.

## 02 · Install prerequisites

This guide targets Linux (including an Ubuntu shell under WSL), Git 2.36 or newer, OpenSSH, and Python 3.9 or newer. Python is used only to run the one-time wizard; ordinary Git operations remain native.

On Debian or Ubuntu:

```bash
sudo apt update
sudo apt install -y git openssh-client python3

git --version
ssh -V
python3 --version
```

Run the setup as your normal user, **not with sudo**. Before starting, know the username of each GitHub user, the repository-owner slugs it should service, and the verified commit email or precise noreply email for that user. You can find verified emails at https://github.com/settings/emails.

## 03 · Run the interactive wizard

Save the companion script as `setup-github-accounts.py`, or copy the complete source in Appendix A into a file with that name.

```bash
chmod +x setup-github-accounts.py
./setup-github-accounts.py
```

The wizard asks how many distinct GitHub user accounts to configure, then repeats these questions for each one:

| Prompt | Example input |
|---|---|
| How many GitHub user accounts? | `3` |
| GitHub login username | `example-developer` |
| Repository owners | `example-developer,example-studio` |
| Commit author name | `Example Developer` |
| Verified GitHub commit email | Your verified email |
| SSH key: new / reuse | Press Enter for **new** |

**New SSH keys are the default.** The wizard generates Ed25519 keys with an increased passphrase-derivation work factor and prompts you to protect each new private key with a passphrase. If a proposed filename already exists, it chooses a new numbered filename rather than overwriting it. Choose **reuse** only if you intentionally want to keep a valid existing private/public key pair.

On a rerun, choose reuse for an already-working identity if you do not intend to rotate it. New keys require registration and do not automatically revoke older keys.

The wizard:

1. Collects and displays a proposed account-to-owner mapping for confirmation.
2. Creates missing configuration directories and backs up existing direct Git/SSH configuration and managed profiles (not private keys).
3. Detects matching stale URL overrides, including the old tutorial placeholder and formatting characters in owner slugs, and asks before removing them.
4. Adds the modular SSH include at the top of the main SSH configuration and generates one host profile per owner.
5. Generates or deliberately reuses one SSH key pair per user account.
6. Configures owner-specific URL rewriting for SSH, HTTPS and ssh:// URLs.
7. Configures commit attribution and runs local route and identity tests in temporary repositories.
8. Prints only public keys and guides you through GitHub registration and optional live SSH testing.

If it encounters conflicting SSH rules, a custom Git SSH command, or a profile replacement, it prompts or stops rather than silently overriding unrelated configuration. It is not transactional: a stopped run may have already applied some changes. Review the reported backup before rerunning.

## 04 · Register new public keys

For each account, sign in to the intended GitHub user and open:

https://github.com/settings/ssh/new

Select **Authentication Key**, give it a descriptive name, and paste the public key printed by the wizard. Never upload a private key or paste it into a chat or website.

For organizations using SAML SSO, authorize the key for the organization when required. A valid SSH key does not grant access to a repository by itself: the corresponding user must have permission.

The wizard offers to test each generated alias. You can also test manually:

```bash
ssh -T git@github-owner-example-studio
ssh -T git@github-owner-example-labs
ssh -T git@github-owner-example-personal
```

GitHub normally responds with a greeting naming the authenticated **user**, then explains that shell access is unavailable; exit status 1 is normal for this successful test. Verify the username, not just the presence of a greeting. Before accepting an unfamiliar host key, match its fingerprint against GitHub's published SSH host fingerprints.

An SSH agent may cache passphrases during a login session. OpenSSH can prompt for them directly if no agent is available.

## 05 · What the wizard configures

A typical layout is:

```text
~/.ssh/
├── config
├── id_ed25519_example-developer
├── id_ed25519_example-developer.pub
└── github-owners/
    ├── example-studio.conf
    └── example-developer.conf

~/.config/git/
├── github-owners/
│   ├── example-studio.conf
│   └── example-developer.conf
└── github-setup-backup-<timestamp>/

~/.gitconfig
```

Git commit profiles use the XDG configuration directory if configured. The script creates missing directories automatically; an absent `github-owners` directory is not an error before first setup.

The first line of the main SSH configuration is:

```sshconfig
Include ~/.ssh/github-owners/*.conf
```

A generated profile, for example `~/.ssh/github-owners/example-studio.conf`, contains:

```sshconfig
Host github-owner-example-studio
    HostName github.com
    User git
    IdentityFile ~/.ssh/id_ed25519_example-developer
    IdentitiesOnly yes
    AddKeysToAgent yes
    ControlMaster no
    ControlPath none
```

`IdentitiesOnly` restricts the identities offered, but multiple matching `IdentityFile` entries can still accumulate. Disabling SSH connection multiplexing for these aliases helps prevent accidental session reuse. The wizard validates the effective hostname, user and identity list.

Git receives rules equivalent to:

```gitconfig
[url "git@github-owner-example-studio:example-studio/"]
    insteadOf = git@github.com:example-studio/
    insteadOf = https://github.com/example-studio/
    insteadOf = ssh://git@github.com/example-studio/
```

It also installs conditional includes for all three input URL forms and the explicit alias form, so a clone with any of these remote URLs can load the same per-owner commit name and email.

## 06 · Clone, pull and push normally

Use ordinary GitHub URLs regardless of which account you need:

```bash
git clone git@github.com:example-studio/example-product.git
git clone https://github.com/example-labs/example-research.git
git clone git@github.com:example-personal/example-project.git
```

Git rewrites the host, not the repository owner or destination path. Check the effective routing without connecting to GitHub:

```bash
git ls-remote --get-url git@github.com:example-studio/example-product.git
```

Expected:

```text
git@github-owner-example-studio:example-studio/example-product.git
```

Then work normally:

```bash
cd example-product
git remote get-url origin
git remote get-url --push origin
git var GIT_AUTHOR_IDENT
git var GIT_COMMITTER_IDENT
git ls-remote origin
```

The first two commands check transport routing; the next two check the identity that new commits will use; the final command tests repository access. Once verified, stage the intended changes, commit and push as usual.

Routing persists across terminal sessions and reboots. Passphrase caching may not persist.

## 07 · Migrate an existing setup

A common failure is:

```text
no such identity: /home/<user>/.ssh/id_ed25519_github: No such file or directory
git@github.com: Permission denied (publickey).
```

This usually means an old SSH rule or Git SSH override points to a key that no longer exists, or that Git failed to rewrite an ordinary URL to the intended alias.

Check the actual configuration rather than assuming filenames:

```bash
ls -la ~/.ssh/
cat ~/.ssh/config
ls -la ~/.ssh/github-owners/
git config --global --get-regexp '^url\.'
git config --show-origin --get-all core.sshCommand
printenv | grep -E '^GIT_SSH(_COMMAND)?='
```

If the modular folder does not exist, run the wizard; it creates the folder and required include. Select **new** for fresh keys or **reuse** to retain a working pair. Do not delete an older key simply because its filename differs from that used in a tutorial.

The wizard detects direct global URL rules for selected owner prefixes, including equivalent prefixes containing invisible Unicode formatting characters, and the literal `YOUR-PERSONAL-USERNAME` placeholder. Confirm replacement of those rules when prompted. Unrelated routes are retained.

Legacy SSH host definitions remain in the main configuration, so existing unrelated hosts continue to use their settings. If a legacy `Host *` section adds a stale identity to the new aliases, limit that rule to the intended hosts, for example:

```sshconfig
Host * !github-owner-*
    # Existing key-specific settings go here.
```

Do not exclude unrelated security settings just to remove one legacy key. Check every effective identity:

```bash
ssh -G github-owner-example-studio |
    grep -E '^(hostname|user|identityfile|identitiesonly|controlpath) '
```

You should see hostname `github.com`, user `git`, the chosen private-key path and `identitiesonly yes`. If extra keys appear, inspect the main config and other included or system-wide SSH configuration files.

The wizard works with direct Git configuration in the conventional global and XDG locations. Existing settings in other included files, custom Git config environment variables, more-specific URL rewrites or system configuration can require manual review. Its route test will flag conflicts for the tested URL forms, but cannot test every repository-specific override.

### Already cloned repositories

Review and normalize an old alias only after confirming the owner and repository:

```bash
cd /path/to/existing/repository
git config --get remote.origin.url
git remote -v

git remote set-url origin git@github.com:example-studio/example-product.git

git remote get-url origin
git remote get-url --push origin
git var GIT_AUTHOR_IDENT
```

An explicit push URL may override the fetch URL. Inspect it with `git config --get-all remote.origin.pushurl` and update it only if it is obsolete.

Older repositories can also contain local identity or SSH overrides:

```bash
git config --show-origin --get-regexp '^(user\.|author\.|committer\.|core\.sshcommand$)'
```

Only if you confirm the local settings are obsolete, remove them in that repository:

```bash
git config --local --unset-all user.name || true
git config --local --unset-all user.email || true
git config --local --unset-all core.sshCommand || true
```

Explicit author/committer settings, environment variables and signing keys may affect metadata independently.

## 08 · Troubleshooting

| Symptom | Action |
|---|---|
| Missing key or wrong username | Check `ssh -G <alias>` and `ssh -vT git@<alias>`; verify the selected key and login. |
| Alias does not resolve | Verify the Include line and generated profile in `~/.ssh/github-owners/`. |
| Ordinary URL uses the wrong key | Run `git ls-remote --get-url <URL>` and check Git's effective rewrite rules. |
| Permission denied | Confirm registration, passphrase, local permissions and SSO authorization. |
| Repository not found | Confirm the owner/repo and GitHub user's access permissions. |
| Wrong commit email | Inspect `git var GIT_AUTHOR_IDENT` and `git config --show-origin --get user.email`. |
| HTTPS password prompt | Check the owner slug and URL rewrite (including invisible characters or case). |
| Works until reboot | Re-enter the SSH key passphrase or unlock the agent. |
| Setup reports a conflict | Inspect the named override and backup; resolve the conflicting rule and rerun. |
| Fork with several remotes | Routing is per remote; commit identity is repository-wide. Multiple matching profiles can load; set intended local author metadata explicitly. |

Git chooses the longest matching URL rewrite prefix. If multiple rules match, inspect the actual effective URL rather than assuming the intended rule won.

## 09 · Add accounts, rotate keys or restore configuration

To add another account, run the wizard again and enter only the accounts and repository owners you want to add or update. Existing unrelated owner profiles and keys are retained. For a new key of an existing account, approve replacement of that owner's profile and register the new public key before use. Revoke the old key in GitHub only after verifying that it is no longer needed.

To remove one owner, first review its settings and stored remotes. With the correct owner substituted, remove only its managed routing section and conditional includes:

```bash
OWNER=example-studio
ALIAS=github-owner-$OWNER
PROFILE="${XDG_CONFIG_HOME:-$HOME/.config}/git/github-owners/$OWNER.conf"

git config --file "$HOME/.gitconfig" --remove-section \
    "url.git@$ALIAS:$OWNER/" || true

for prefix in 'git@github.com:' 'https://github.com/' 'ssh://git@github.com/'; do
    git config --file "$HOME/.gitconfig" --fixed-value --unset-all \
        "includeIf.hasconfig:remote.*.url:$prefix$OWNER/**.path" "$PROFILE" || true
done

git config --file "$HOME/.gitconfig" --fixed-value --unset-all \
    "includeIf.hasconfig:remote.*.url:git@$ALIAS:$OWNER/**.path" "$PROFILE" || true

rm -i "$HOME/.ssh/github-owners/$OWNER.conf" "$PROFILE"
```

This leaves the private/public key pair intact, since another owner may share it. For a full rollback, open the backup directory reported by the wizard, inspect `manifest.txt`, and restore only the configuration entries that need rollback; files marked NEW did not previously exist. Avoid overwriting unrelated changes made after the backup.

For stronger commit safeguards, you can optionally remove fallback global name/email and enable `user.useConfigOnly true` after reviewing all system/global and included identities. This is not enabled by the wizard because it could disrupt unrelated repositories. Previously created commits are not changed.

## References

- [Git configuration: URL rewriting and conditional includes](https://git-scm.com/docs/git-config)
- [Git configuration reference for 2.36](https://git-scm.com/docs/git-config/2.36.0)
- [GitHub: managing multiple accounts](https://docs.github.com/en/account-and-profile/how-tos/account-management/managing-multiple-accounts)
- [GitHub: generating SSH keys](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/generating-a-new-ssh-key-and-adding-it-to-the-ssh-agent)
- [GitHub: testing SSH connections](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/testing-your-ssh-connection)
- [GitHub: published SSH host fingerprints](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints)
- [OpenSSH: ssh_config](https://man.openbsd.org/ssh_config)

---

## Appendix A · Complete interactive setup wizard

Copy the following into `setup-github-accounts.py`, or use the companion file.

```python
#!/usr/bin/env python3
"""Interactive GitHub SSH and commit identity setup for Linux (Git >= 2.36)."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from datetime import datetime
from pathlib import Path


def run(*args, capture=False, check=True):
    return subprocess.run(args, text=True, check=check,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.PIPE if capture else None)


def ask(label, default=None):
    suffix = f" [{default}]" if default is not None else ""
    return input(f"{label}{suffix}: ").strip() or (default or "")


def yes(label, default=False):
    while True:
        answer = ask(label + (" [Y/n]" if default else " [y/N]")).lower()
        if answer in ("", "y", "yes", "n", "no"):
            return default if not answer else answer in ("y", "yes")


def slug(value):
    return bool(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,38})", value))


def required(label):
    while True:
        value = ask(label)
        if value:
            return value
        print("Please enter a value.")


def gitfile(path, *args, **kwargs):
    return run("git", "config", "--file", str(path), "--no-includes", *args, **kwargs)


def entries(path, pattern):
    if not path.exists():
        return []
    result = gitfile(path, "--null", "--get-regexp", pattern, capture=True, check=False)
    if result.returncode not in (0, 1):
        raise RuntimeError(f"Cannot parse {path}: {result.stderr}")
    return [tuple(item.split("\n", 1)) for item in result.stdout.split("\0") if item]


def add(path, key, value):
    existing = gitfile(path, "--get-all", key, capture=True, check=False)
    if value not in existing.stdout.splitlines():
        gitfile(path, "--add", key, value)


def write(path, content):
    if path.is_symlink():
        raise RuntimeError(f"Refusing to replace symlink: {path}")
    fd, name = tempfile.mkstemp(prefix=".github-setup-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(content)
        os.replace(name, path)
        path.chmod(0o600)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def normalized(value):
    return "".join(c for c in value if unicodedata.category(c) != "Cf")


def prefixes(owner):
    return [f"git@github.com:{owner}/", f"https://github.com/{owner}/",
            f"ssh://git@github.com/{owner}/"]


def main():
    os.umask(0o077)
    for tool in ("git", "ssh", "ssh-keygen"):
        if not shutil.which(tool):
            raise RuntimeError(f"Install {tool} first.")
    version = re.search(r"(\d+)\.(\d+)", run("git", "--version", capture=True).stdout)
    if not version or tuple(map(int, version.groups())) < (2, 36):
        raise RuntimeError("Git 2.36 or newer is required.")
    for var in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS",
                "GIT_SSH_COMMAND", "GIT_SSH"):
        if os.environ.get(var):
            raise RuntimeError(f"{var} is set. Review/unset it before running this wizard.")

    home = Path.home()
    sshdir = home / ".ssh"
    sshprofiles = sshdir / "github-owners"
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", str(home / ".config")))
    gitprofiles = xdg / "git" / "github-owners"
    global_git = home / ".gitconfig"
    xdg_git = xdg / "git" / "config"
    sshconfig = sshdir / "config"
    global_files = list(dict.fromkeys((xdg_git, global_git)))
    for path in (sshdir, sshprofiles, gitprofiles):
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    sshdir.chmod(0o700)
    sshprofiles.chmod(0o700)
    gitprofiles.chmod(0o700)

    print("\nGitHub account setup — creates separate SSH keys by default.")
    print("No existing keys are deleted or overwritten. One user can own several routes.")
    while True:
        count = ask("How many GitHub user accounts do you want to configure?", "3")
        if count.isascii() and count.isdigit() and 1 <= int(count) <= 100:
            count = int(count)
            break
        print("Enter an integer from 1 to 100.")
    plans = []
    used_owners = set()
    used_logins = set()
    used_keys = set()
    for index in range(count):
        print(f"\nAccount {index+1} of {count}")
        while True:
            login = required("GitHub login username").lower()
            if slug(login) and login not in used_logins:
                break
            print("Enter a valid, distinct GitHub username; use multiple owners below.")
        used_logins.add(login)
        while True:
            owners = [s.strip().lower() for s in ask(
                "Repository owners (comma-separated usernames or organization slugs)", login).split(",")]
            if (all(slug(s) for s in owners) and len(set(owners)) == len(owners)
                    and not used_owners.intersection(owners)):
                break
            print("Enter unique valid owners; each owner can route to only one account.")
        used_owners.update(owners)
        name = required("Commit author name")
        email = required("Verified GitHub commit email (or account noreply address)")
        suggested = sshdir / f"id_ed25519_{login}"
        while True:
            mode = ask("SSH key: new / reuse", "new").lower()
            if mode not in ("new", "reuse"):
                continue
            if mode == "new":
                key = suggested
                i = 2
                while os.path.lexists(key) or os.path.lexists(str(key) + ".pub"):
                    key = sshdir / f"id_ed25519_{login}_{i}"
                    i += 1
                break
            print("Existing public-key filenames:")
            for pub in sorted(sshdir.glob("*.pub")):
                print("  " + pub.name.removesuffix(".pub"))
            filename = ask("Existing private-key filename under ~/.ssh", suggested.name)
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", filename) or filename in (".", ".."):
                print("Use a filename, not a path.")
                continue
            key = sshdir / filename
            if key.is_file() and Path(str(key) + ".pub").is_file():
                if key.resolve() in used_keys:
                    print("This key is already selected for another account.")
                    continue
                break
            print("Both private and public key files must exist; choose another or create new.")
        used_keys.add(key.resolve())
        plans.append((login, owners, name, email, key, mode))

    print("\nPlanned configuration:")
    for login, owners, name, email, key, mode in plans:
        print(f"  {login}: {', '.join(owners)} -> {key.name} ({mode}); {name} <{email}>")
    if not yes("Apply this plan?", True):
        return

    # Back up direct config files and managed profiles, never private keys.
    backup = gitprofiles.parent / ("github-setup-backup-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    backup.mkdir(mode=0o700)
    originals = [sshconfig, *global_files]
    originals += [sshprofiles / f"{owner}.conf" for owner in sorted(used_owners)]
    originals += [gitprofiles / f"{owner}.conf" for owner in sorted(used_owners)]
    with (backup / "manifest.txt").open("w") as manifest:
        for n, path in enumerate(originals):
            if path.is_symlink():
                raise RuntimeError(f"Refusing to edit symlink: {path}")
            saved = backup / f"{n}-{path.name}"
            if path.exists():
                shutil.copy2(path, saved)
                saved.chmod(0o600)
                manifest.write(f"{saved.name} -> {path}\n")
            else:
                manifest.write(f"NEW -> {path}\n")
    print(f"Configuration backup: {backup}")

    # Discover direct legacy URL rewrite rules; remove only claimed routes and known
    # placeholder rules, after explicit confirmation. Preserve unrelated settings.
    known = {p for owner in used_owners for p in prefixes(owner)}
    conflicts = []
    for path in global_files:
        for key, val in entries(path, r"^url\."):
            if not key.lower().endswith(".insteadof"):
                continue
            clean = normalized(val)
            if clean in known or "YOUR-PERSONAL-USERNAME/" in clean:
                conflicts.append((path, key, val))
    if conflicts:
        print("\nMatching existing URL rules to replace (including placeholders):")
        for path, key, val in conflicts:
            print(f"  {path}: {key} = {val!r}")
        if not yes("Replace these matching rules?", True):
            raise RuntimeError("No changes applied to routing; resolve the conflicts and rerun.")

    for path in global_files:
        for key, val in entries(path, r"^core\.sshcommand$"):
            print(f"Existing SSH override in {path}: {val}")
            if not yes("Remove this override so native SSH profiles can select keys?", False):
                raise RuntimeError("Existing core.sshCommand must be reviewed before setup.")
            gitfile(path, "--fixed-value", "--unset-all", key, val)

    # Add a top-level Include without dropping legacy SSH settings or unrelated hosts.
    include = "Include ~/.ssh/github-owners/*.conf"
    prior = sshconfig.read_text() if sshconfig.exists() else ""
    lines = [line for line in prior.splitlines()
             if line.strip().lower() != include.lower()]
    write(sshconfig, include + "\n" + "\n".join(lines) + "\n")

    for login, owners, name, email, key, mode in plans:
        if mode == "new":
            if os.path.lexists(key) or os.path.lexists(str(key) + ".pub"):
                raise RuntimeError(f"Key path appeared unexpectedly: {key}")
            print(f"\nCreating {key.name}; choose a strong passphrase when prompted.")
            run("ssh-keygen", "-t", "ed25519", "-a", "100", "-C", email, "-f", str(key))
        key.chmod(0o600)
        Path(str(key) + ".pub").chmod(0o644)
        for owner in owners:
            alias = f"github-owner-{owner}"
            profile = sshprofiles / f"{owner}.conf"
            content = (f"Host {alias}\n"
                       "    HostName github.com\n    User git\n"
                       f"    IdentityFile ~/.ssh/{key.name}\n"
                       "    IdentitiesOnly yes\n    AddKeysToAgent yes\n"
                       "    ControlMaster no\n    ControlPath none\n")
            if profile.exists() and profile.read_text() != content:
                if not yes(f"Replace existing managed SSH profile {profile}?", False):
                    raise RuntimeError("Profile conflict; review the backup and rerun.")
            write(profile, content)
            result = run("ssh", "-G", alias, capture=True)
            fields = [line.split(" ", 1) for line in result.stdout.splitlines() if " " in line]
            identities = {str(Path(v).expanduser()) for k, v in fields if k == "identityfile"}
            if (("hostname", "github.com") not in map(tuple, fields)
                or ("user", "git") not in map(tuple, fields)
                or ("identitiesonly", "yes") not in map(tuple, fields)
                or identities != {str(key)}):
                raise RuntimeError(f"SSH configuration conflict for {alias}: identities={identities}. "
                                   "Check ssh -G and broad Host * rules; backup preserved.")

    # Routing is added only once the local SSH profile resolution has been checked.
    for path, key, val in dict.fromkeys(conflicts):
        gitfile(path, "--fixed-value", "--unset-all", key, val, check=False)
    global_git.touch(mode=0o600, exist_ok=True)
    for login, owners, name, email, key, mode in plans:
        for owner in owners:
            alias = f"github-owner-{owner}"
            gitprofile = gitprofiles / f"{owner}.conf"
            if gitprofile.exists() and not yes(f"Update existing commit profile {gitprofile}?", True):
                raise RuntimeError("Commit profile update declined.")
            gitfile(gitprofile, "--replace-all", "user.name", name)
            gitfile(gitprofile, "--replace-all", "user.email", email)
            gitprofile.chmod(0o600)
            target = f"git@{alias}:{owner}/"
            for source in prefixes(owner):
                add(global_git, f"url.{target}.insteadOf", source)
                add(global_git, f"includeIf.hasconfig:remote.*.url:{source}**.path", str(gitprofile))
            add(global_git, f"includeIf.hasconfig:remote.*.url:{target}**.path", str(gitprofile))

    print("\nChecking effective routing and commit attribution in temporary repositories...")
    for login, owners, name, email, key, mode in plans:
        for owner in owners:
            alias = f"github-owner-{owner}"
            expected = f"git@{alias}:{owner}/setup-check.git"
            with tempfile.TemporaryDirectory() as tmp:
                run("git", "-C", tmp, "init", "-q")
                for prefix in prefixes(owner) + [f"git@{alias}:{owner}/"]:
                    url = prefix + "setup-check.git"
                    actual = run("git", "-C", tmp, "ls-remote", "--get-url", url, capture=True).stdout.strip()
                    if actual != expected:
                        raise RuntimeError(f"Unexpected route: {url} -> {actual}; inspect other Git configs.")
                    run("git", "-C", tmp, "config", "remote.origin.url", url)
                    for field, expected_value in (("user.name", name), ("user.email", email)):
                        actual_value = run("git", "-C", tmp, "config", "--get", field,
                                           capture=True, check=False).stdout.strip()
                        if actual_value != expected_value:
                            raise RuntimeError(f"Commit profile conflict for {owner}: {field}={actual_value}")
            print(f"  {owner}: local routing and commit profile OK")

    for login, owners, name, email, key, mode in plans:
        print(f"\nGitHub account: {login}")
        print("Register ONLY this public key as an Authentication Key:")
        print(Path(str(key) + ".pub").read_text().strip())
        print("https://github.com/settings/ssh/new")
        print("Sign in as the intended login; authorize organization SSO if required.")
        if yes("Key registered and ready to test now?", True):
            for owner in owners:
                alias = f"github-owner-{owner}"
                print(f"Expected GitHub greeting: Hi {login}! (exit code 1 is normal).")
                run("ssh", "-T", f"git@{alias}", check=False)
        else:
            print("Later, test: " + ", ".join(f"ssh -T git@github-owner-{o}" for o in owners))
    print("\nLocal setup complete. Verify GitHub greetings and repository permissions before use.")
    print(f"Backup: {backup}")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.CalledProcessError, KeyboardInterrupt, EOFError) as exc:
        print(f"\nSetup stopped: {exc}\nPrior changes may remain. Review the configuration backup and rerun.",
              file=sys.stderr)
        sys.exit(1)

```

---

**NEXYRA** · Developer Engineering Guides

*One CLI. Multiple Git accounts. The right identity for every configured repository owner.*
