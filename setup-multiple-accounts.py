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
