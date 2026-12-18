<!--
Title: Manage Multiple Git Accounts from One CLI
Slug: manage-multiple-git-accounts-from-one-cli
Publisher: Nexyra
-->

# NEXYRA

## Manage Multiple Git Accounts from One CLI

**A practical engineering guide to SSH authentication and automatic Git identity routing**

`GIT` · `SSH` · `LINUX` · `DEVELOPER TOOLING`

---

Managing several GitHub accounts on a single machine shouldn't require logging in and out, changing your Git email before each commit, or remembering which SSH key to use. Configure it once, and Git can choose the correct account based on the owner of the repository you're working with.

This guide uses native Git and OpenSSH features. There is no custom Git wrapper, third-party credential manager, or account-switching command to remember.

> **What you will build:** Three independent SSH identities, automatic routing for clone, fetch, pull and push, and automatic commit attribution. The same configuration works for additional owners without requiring changes to the repositories themselves.

### Contents

- [01 · Understand the architecture](#01--understand-the-architecture)
- [02 · Prepare your workstation](#02--prepare-your-workstation)
- [03 · Create the reusable setup script](#03--create-the-reusable-setup-script)
- [04 · Configure three accounts](#04--configure-three-accounts)
- [05 · Register and verify SSH keys](#05--register-and-verify-ssh-keys)
- [06 · Work with any repository](#06--work-with-any-repository)
- [07 · Existing repositories and safeguards](#07--existing-repositories-and-safeguards)
- [08 · Troubleshooting](#08--troubleshooting)
- [09 · Add more accounts or uninstall](#09--add-more-accounts-or-uninstall)

---

## 01 · Understand the architecture

### One workstation. Three identities.

| Repository owner (example) | SSH key | SSH host alias | Commit identity |
| :--- | :--- | :--- | :--- |
| `sample-personal` | `id_ed25519_sample-personal` | `github-owner-sample-personal` | Personal account |
| `sample-studio` | `id_ed25519_sample-studio` | `github-owner-sample-studio` | Studio account |
| `sample-labs` | `id_ed25519_sample-labs` | `github-owner-sample-labs` | Labs account |

All owners, names and example emails in this guide are illustrative. Replace them with your actual GitHub usernames or organization slugs and verified account emails. Use lowercase owner slugs consistently in URLs and configuration; Git's matching is case-sensitive even though GitHub owner names are not.

A GitHub organization is a repository owner, not an SSH login identity. An SSH key is registered to a GitHub user with access to that organization. Put the key on the user account that should perform Git operations. If one user manages multiple organizations, you may choose to route those organizations to the same account; this guide shows three separate keys for three distinct account profiles.

### How Git selects the right account

```mermaid
flowchart LR
    A[Git clone / push / pull] --> B[Repository owner in remote URL]
    B --> C[Git URL rewrite]
    C --> D[SSH host alias]
    D --> E[Designated private key]
    E --> F[GitHub user authentication]
    B --> G[Conditional Git config]
    G --> H[Commit name and email]
```

- **`url.insteadOf`** rewrites recognized repository URLs to an SSH host alias. This works even during a first clone, before a local repository exists.
- **`IdentityFile` + `IdentitiesOnly yes`** tell OpenSSH which key to offer for the alias.
- **`includeIf.hasconfig:remote.*.url`** loads account-specific commit metadata from a repository's configured remote URL.

Authentication and commit attribution are different. The SSH key determines which account may access a repository; the commit email determines which account receives attribution for new commits. Configure both.

## 02 · Prepare your workstation

This tutorial targets Ubuntu and other Linux systems with Bash, OpenSSH and **Git 2.36 or newer**. It also works in a Linux shell under WSL. On other operating systems make sure Bash, OpenSSH and the necessary Git version are available before adapting the commands.

```bash
sudo apt update
sudo apt install -y git openssh-client

git --version
ssh -V
```

Back up your personal configuration before changing it (existing keys are not copied or modified):

```bash
mkdir -p ~/.ssh ~/.config/git
chmod 700 ~/.ssh
backup="$HOME/.config/git/account-backup-$(date +%Y%m%d-%H%M%S)"
mkdir -m 700 -p "$backup"
for file in "$HOME/.gitconfig" "$HOME/.ssh/config" "$HOME/.config/git/config"; do
    if [[ -f "$file" ]]; then
        if [[ "$file" == "$HOME/.config/git/config" ]]; then
            cp -p "$file" "$backup/git-xdg-config"
        else
            cp -p "$file" "$backup/$(basename "$file")"
        fi
    fi
done
printf 'Backups saved to %s\n' "$backup"
```

### Enable modular SSH configuration

Create a directory for the generated host profiles:

```bash
mkdir -p ~/.ssh/github-owners
chmod 700 ~/.ssh/github-owners
nano ~/.ssh/config
```

Add the following line at the **top** of `~/.ssh/config`, before any `Host` or `Match` sections. If the line already exists there, do not add it twice.

```sshconfig
Include ~/.ssh/github-owners/*.conf
```

Save and close the file, then restrict its permissions:

```bash
chmod 600 ~/.ssh/config
```

> **Existing SSH configuration:** Broad rules such as `Host *` with `IdentityFile` can add more keys even when `IdentitiesOnly yes` is set. Review `ssh -G` in Step 05. If necessary, exclude `github-owner-*` from generic key-specific rules (for example, `Host * !github-owner-*`). Preserve settings required by unrelated hosts.

## 03 · Create the reusable setup script

Save the following as `setup-github-owner.sh`. Run this script once per owner. It prompts for commit details, creates a passphrase-protected key if you choose a passphrase, creates an isolated SSH alias and commit profile, and registers URL-routing rules. It refuses to silently overwrite private keys or existing conflicting SSH alias definitions.

```bash
#!/usr/bin/env bash
set -euo pipefail
umask 077

# Usage: ./setup-github-owner.sh <github-owner>
OWNER="${1:-}"
if [[ ! "$OWNER" =~ ^[a-z0-9][a-z0-9-]*$ ]]; then
    echo "Usage: $0 <lowercase-github-owner>" >&2
    exit 1
fi

# Remote-URL conditional includes require Git >= 2.36.
read -r _ _ VERSION _ < <(git --version)
IFS=. read -r MAJOR MINOR _ <<< "$VERSION"
if (( MAJOR < 2 || (MAJOR == 2 && MINOR < 36) )); then
    echo "Git 2.36 or later is required." >&2
    exit 1
fi

HOST="github-owner-$OWNER"
KEY="$HOME/.ssh/id_ed25519_$OWNER"
SSH_PROFILE="$HOME/.ssh/github-owners/$OWNER.conf"
GIT_PROFILE="$HOME/.config/git/github-owners/$OWNER.conf"

mkdir -p "$HOME/.ssh/github-owners" "$HOME/.config/git/github-owners"
chmod 700 "$HOME/.ssh" "$HOME/.ssh/github-owners" "$HOME/.config/git/github-owners"

read -rp 'Commit author name: ' NAME
read -rp 'Verified GitHub commit email: ' EMAIL
if [[ -z "$NAME" || -z "$EMAIL" ]]; then
    echo 'Name and email are required.' >&2
    exit 1
fi

# Generate a key only when no existing key pair is present.
if [[ -e "$KEY" || -e "$KEY.pub" ]]; then
    if [[ ! -f "$KEY" || ! -f "$KEY.pub" ]]; then
        echo "Incomplete key pair at $KEY; inspect it manually." >&2
        exit 1
    fi
    read -rp "Key already exists. Reuse $KEY? [y/N] " REUSE
    [[ "$REUSE" =~ ^[yY]$ ]] || exit 1
else
    ssh-keygen -t ed25519 -a 100 -C "$EMAIL" -f "$KEY"
fi
chmod 600 "$KEY"
chmod 644 "$KEY.pub"

# Isolated alias; disable multiplexing to prevent connection reuse
# between accounts that resolve to the same GitHub host.
TEMP_PROFILE=$(mktemp "$HOME/.ssh/github-owners/.profile.XXXXXX")
trap 'rm -f "$TEMP_PROFILE"' EXIT
cat > "$TEMP_PROFILE" <<EOF
Host $HOST
    HostName github.com
    User git
    IdentityFile ~/.ssh/id_ed25519_$OWNER
    IdentitiesOnly yes
    ControlMaster no
    ControlPath none
EOF

if [[ -e "$SSH_PROFILE" ]] && ! cmp -s "$TEMP_PROFILE" "$SSH_PROFILE"; then
    echo "Conflicting SSH profile: $SSH_PROFILE. Review it manually." >&2
    exit 1
fi
mv "$TEMP_PROFILE" "$SSH_PROFILE"
chmod 600 "$SSH_PROFILE"

# Only continue once the alias is active in OpenSSH.
if ! ssh -G "$HOST" 2>/dev/null | grep -Fx 'hostname github.com' >/dev/null; then
    echo 'SSH alias is not active. Check the Include line in ~/.ssh/config.' >&2
    exit 1
fi

# Set the repository-specific author profile. A repeated run updates
# the name and email with the newly entered values.
git config --file "$GIT_PROFILE" user.name "$NAME"
git config --file "$GIT_PROFILE" user.email "$EMAIL"

# Avoid duplicate configuration entries on repeated runs.
add_global_value() {
    local key="$1" value="$2"
    if ! git config --global --get-all "$key" | grep -Fxq -- "$value"; then
        git config --global --add "$key" "$value"
    fi
}

# Route both push and fetch. HTTPS URLs for this owner are converted
# to SSH, and ordinary SSH clone URLs are redirected to its alias.
for prefix in 'git@github.com:' 'https://github.com/' 'ssh://git@github.com/'; do
    add_global_value "url.git@$HOST:$OWNER/.insteadOf" "$prefix$OWNER/"
    add_global_value "includeIf.hasconfig:remote.*.url:$prefix$OWNER/**.path" "$GIT_PROFILE"
done

# Match repositories that already use the explicit SSH alias, too.
add_global_value "includeIf.hasconfig:remote.*.url:git@$HOST:$OWNER/**.path" "$GIT_PROFILE"

printf '\nConfigured owner: %s\nSSH alias: %s\n' "$OWNER" "$HOST"
printf '\nCOPY ONLY THIS PUBLIC KEY INTO GITHUB:\n'
cat "$KEY.pub"
printf '\nRegister at: https://github.com/settings/ssh/new\n'
printf 'Then test: ssh -T git@%s\n' "$HOST"
```

Make it executable:

```bash
chmod +x setup-github-owner.sh
```

When generating a key, choose a strong passphrase. Only the public key (`.pub`) should ever be copied to GitHub. Never paste or publish the private key.

## 04 · Configure three accounts

Run the same script three times, replacing the example owners with actual repository owner slugs:

```bash
./setup-github-owner.sh sample-personal
./setup-github-owner.sh sample-studio
./setup-github-owner.sh sample-labs
```

Example inputs:

| Owner argument | Author name | GitHub commit email (illustrative) |
| :--- | :--- | :--- |
| `sample-personal` | Personal Developer | `personal@example.com` |
| `sample-studio` | Studio Developer | `studio@example.com` |
| `sample-labs` | Labs Developer | `labs@example.com` |

Use a verified email or the precise `noreply` email shown in each GitHub account's [email settings](https://github.com/settings/emails). The example addresses above are placeholders, not usable credentials.

### Files created

```text
~/.ssh/
├── config                     # Includes the generated host profiles
├── id_ed25519_sample-personal  # Private key
├── id_ed25519_sample-personal.pub
├── id_ed25519_sample-studio
├── id_ed25519_sample-studio.pub
├── id_ed25519_sample-labs
├── id_ed25519_sample-labs.pub
└── github-owners/
    ├── sample-personal.conf
    ├── sample-studio.conf
    └── sample-labs.conf

~/.config/git/github-owners/
├── sample-personal.conf
├── sample-studio.conf
└── sample-labs.conf

~/.gitconfig                   # URL routing and conditional includes*
```

\* `git config --global` may use `~/.config/git/config` instead, depending on existing configuration and environment.

## 05 · Register and verify SSH keys

Sign into each intended GitHub user account in your browser. Go to [Settings → SSH and GPG keys → New SSH key](https://github.com/settings/ssh/new). Select **Authentication Key** and paste that account's public key.

To retrieve the public keys again:

```bash
cat ~/.ssh/id_ed25519_sample-personal.pub
cat ~/.ssh/id_ed25519_sample-studio.pub
cat ~/.ssh/id_ed25519_sample-labs.pub
```

Register each key with its intended user, not with the wrong account or as a repository deploy key. If an organization uses SAML SSO, it may require you to authorize the key for that organization after registration.

### Optional: cache passphrases in your current login session

Run these commands **in your interactive shell**, not inside the setup script. This lets the shell retain the agent connection. If your desktop already provides a working agent, the first command reuses it.

```bash
status=0
ssh-add -l >/dev/null 2>&1 || status=$?
# Exit status 1 means an empty but working agent; 2 means no agent.
if [[ "$status" -eq 2 ]]; then
    eval "$(ssh-agent -s)"
fi

ssh-add ~/.ssh/id_ed25519_sample-personal
ssh-add ~/.ssh/id_ed25519_sample-studio
ssh-add ~/.ssh/id_ed25519_sample-labs
```

If you choose not to use an agent, OpenSSH can prompt for a key passphrase directly. An agent can cache passphrases separately from the persistent routing configuration; rebooting may require unlocking your keys again.

### Verify the selected identity

```bash
ssh -G github-owner-sample-personal | grep -E '^(hostname|user|identityfile|identitiesonly|controlpath) '
ssh -G github-owner-sample-studio | grep -E '^(hostname|user|identityfile|identitiesonly|controlpath) '
ssh -G github-owner-sample-labs | grep -E '^(hostname|user|identityfile|identitiesonly|controlpath) '
```

Each alias should resolve to `github.com`, user `git`, and only its intended key. If other identities appear, clean up conflicting broad SSH rules before proceeding.

Test each alias:

```bash
ssh -T git@github-owner-sample-personal
ssh -T git@github-owner-sample-studio
ssh -T git@github-owner-sample-labs
```

Expected response (the username will be your actual GitHub **user**, not necessarily the repository owner):

```text
Hi USERNAME! You've successfully authenticated, but GitHub does not provide shell access.
```

GitHub normally returns exit code `1` for this successful no-shell test. Verify the returned username for every alias. On a first connection, verify the host fingerprint against [GitHub's published SSH host fingerprints](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints) before accepting it.

## 06 · Work with any repository

### Clone normally

Use GitHub's ordinary URL formats. Replace the example owner and repository names with actual values.

```bash
git clone https://github.com/sample-personal/my-project.git
git clone git@github.com:sample-studio/product.git
git clone git@github.com:sample-labs/research.git
```

Git automatically transforms the destination internally:

| You enter | Git uses for SSH authentication |
| :--- | :--- |
| `https://github.com/sample-personal/my-project.git` | `git@github-owner-sample-personal:sample-personal/my-project.git` |
| `git@github.com:sample-studio/product.git` | `git@github-owner-sample-studio:sample-studio/product.git` |
| `git@github.com:sample-labs/research.git` | `git@github-owner-sample-labs:sample-labs/research.git` |

> URL rewriting selects the transport and key. It does **not** change which repository receives a push. The remote's repository path and owner remain the same. GitHub still enforces the authenticated account's access permissions.

### Commit and push as usual

```bash
cd product
git status
git remote get-url origin
git remote get-url --push origin
git var GIT_AUTHOR_IDENT
git var GIT_COMMITTER_IDENT

# Stage only the files you intend to commit.
git add path/to/changed-file
git commit -m "Update product"
git push
```

No account switching is required when changing directories. For a non-destructive network check, use `git ls-remote origin`; a push dry run (`git push --dry-run`) can help test push routing, although server rules may still reject a subsequent real push.

### Why this works even in new repositories

The script registers global URL rewrite rules before cloning. After a repository has an `origin` URL, Git's conditional includes inspect its stored remote URL and load the author profile. No separate per-clone initialization is required for a recognized owner.

## 07 · Existing repositories and safeguards

### Inspect an existing repository

```bash
cd /path/to/existing/repository

# Stored URL (before URL rewriting)
git config --get remote.origin.url

# Effective URLs (after rewriting)
git remote get-url origin
git remote get-url --push origin

# Where the active commit settings came from
git config --show-origin --get user.name
git config --show-origin --get user.email
```

If the stored URL is already in a supported format, no change is needed. If it uses an old SSH alias, normalize the remote to the standard GitHub URL:

```bash
git remote set-url origin git@github.com:sample-studio/product.git
```

Do this **only** after confirming the intended owner and repository. If a separate push URL exists (`git config --get-all remote.origin.pushurl`), review it as well. Explicit push URLs, `remote.pushDefault`, branch push remotes and push-rewriting rules can alter where Git pushes.

### Local identity overrides

Repositories previously configured with local `user.name`, `user.email`, `author.*`, `committer.*` or a custom SSH command can override global settings. Inspect first:

```bash
git config --show-origin --get-regexp '^(user\.|author\.|committer\.|core\.sshcommand$)'
```

To remove obsolete local account overrides, only from the intended repository:

```bash
git config --local --unset-all user.name || true
git config --local --unset-all user.email || true
git config --local --unset-all core.sshCommand || true
```

Inspect global `core.sshCommand` and environment variables such as `GIT_SSH_COMMAND`, `GIT_SSH`, `GIT_AUTHOR_EMAIL` and `GIT_COMMITTER_EMAIL` if behavior differs from the setup. Do not remove settings needed by other repositories or SSH hosts. Commit-signing keys and GitHub CLI/API login are separate concerns.

### Optional strict mode: block commits with unknown identity

By default, the script does **not** remove existing global name or email settings. This preserves other workspaces. If you prefer no fallback account, first inspect system/global configuration, then deliberately enable strict mode:

```bash
git config --global --unset-all user.name || true
git config --global --unset-all user.email || true
git config --global user.useConfigOnly true
```

New commits to unconfigured repositories will require an explicitly configured identity, assuming no other identity settings or environment overrides exist. Previously created commits are not changed. This safeguards attribution; it does not block Git transport to unknown owners.

### Forks and repositories with multiple remotes

Clones with one recognized owner are the straightforward case. A repository with both a personal fork (`origin`) and a company repository (`upstream`) can match two conditional profiles. The URL routing remains per remote, but the commit identity is repository-wide. Choose it deliberately:

```bash
git config --local user.name 'Your intended author name'
git config --local user.email 'your-verified-email@example.com'
```

Always inspect `git remote get-url --push <remote>` before pushing to a different owner. You can explicitly choose the destination with `git push origin` or `git push upstream` when permitted.

## 08 · Troubleshooting

| Symptom | What to check |
| :--- | :--- |
| GitHub returns the wrong username | `ssh -G <alias>` and `ssh -vT git@<alias>`; verify only the intended key is offered and no stale shared connection is used. |
| Permission denied (publickey) | Check key registration, file permissions, passphrase, and organization SSO authorization. |
| Repository not found | Confirm owner/repo spelling and authenticated user permissions. Private repos may appear nonexistent without access. |
| HTTPS credential prompt | Inspect `git remote get-url origin`; ensure its owner exactly matches a configured rewrite prefix. |
| Wrong commit email | Run `git var GIT_AUTHOR_IDENT` and `git config --show-origin --get user.email`; check local settings, multiple matching remotes and environment variables. |
| Git still uses another SSH command | Inspect `core.sshCommand`, `GIT_SSH_COMMAND`, and `GIT_SSH`. |
| Conditional identity is ignored | Check Git version (2.36+), stored URL form and case, and whether the owner profile exists. |
| Alias can't resolve | Verify the `Include` line and run `ssh -G <alias>`; the effective hostname must be `github.com`. |
| Works until reboot, then asks for a passphrase | Reopen your SSH agent or enter the passphrase. The routing configuration remains saved. |
| Adding or changing a profile doesn't work as expected | Inspect existing rewrite rules for duplicate or more specific prefixes; Git prefers the longest matching prefix. |

Useful diagnostics:

```bash
git config --global --get-regexp '^(url\.|includeif\.)'
git remote -v
ssh-add -l
```

## 09 · Add more accounts or uninstall

### Add another owner

```bash
./setup-github-owner.sh sample-fourth
```

Register and test its public key as in Step 05. No changes to the first three profiles are required. On a repeated run for an existing owner, the script asks before reusing the key and updates the commit name and email with your new inputs. It does not automatically rotate keys.

### Remove a single owner profile

Set the owner to the actual slug you intend to remove. Inspect the configured entries before making changes:

```bash
OWNER=sample-studio
HOST="github-owner-$OWNER"
GIT_PROFILE="$HOME/.config/git/github-owners/$OWNER.conf"

git config --global --get-all "url.git@$HOST:$OWNER/.insteadOf"
```

Remove only this tutorial's matching rules and generated profiles:

```bash
for prefix in 'git@github.com:' 'https://github.com/' 'ssh://git@github.com/'; do
    git config --global --fixed-value --unset-all \
        "url.git@$HOST:$OWNER/.insteadOf" "$prefix$OWNER/" || true
    git config --global --fixed-value --unset-all \
        "includeIf.hasconfig:remote.*.url:$prefix$OWNER/**.path" "$GIT_PROFILE" || true
done
git config --global --fixed-value --unset-all \
    "includeIf.hasconfig:remote.*.url:git@$HOST:$OWNER/**.path" "$GIT_PROFILE" || true

rm -i "$HOME/.ssh/github-owners/$OWNER.conf" "$GIT_PROFILE"
```

The private and public key files are deliberately preserved. If the key should no longer grant access, remove it from the intended GitHub account, remove it from the SSH agent if loaded, and delete local copies only after confirming the key is not needed by anything else. Bare repository URLs will fall back to your other Git settings; explicit alias URLs must be replaced before they will work again.

If you enabled strict mode and wish to restore prior defaults, review the backup from Step 02 and restore your intended global name, email and `user.useConfigOnly` setting individually. Do not overwrite unrelated configuration that has changed since the backup.

---

## Reference documentation

- [Git — conditional includes and URL rewriting](https://git-scm.com/docs/git-config)
- [Git 2.36 configuration reference](https://git-scm.com/docs/git-config/2.36.0)
- [GitHub — managing multiple accounts](https://docs.github.com/en/account-and-profile/how-tos/account-management/managing-multiple-accounts)
- [GitHub — creating and adding SSH keys](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/generating-a-new-ssh-key-and-adding-it-to-the-ssh-agent)
- [GitHub — testing an SSH connection](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/testing-your-ssh-connection)
- [GitHub — setting your commit email address](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address)
- [OpenSSH — ssh_config manual](https://man.openbsd.org/ssh_config)

---

**NEXYRA** · Developer Engineering Guides

*One CLI. Multiple Git accounts. The right identity for every configured repository owner.*
