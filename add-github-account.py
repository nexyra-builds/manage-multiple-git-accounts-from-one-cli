#!/usr/bin/env python3
"""Add one GitHub user and its repository-owner routes without replacing existing accounts.

Linux / WSL, Python >= 3.9, Git >= 2.36, OpenSSH.
Run as your ordinary user. No third-party Python packages.
"""
import os
import re
import shutil
import stat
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


def ask(prompt, default=""):
    return input(prompt + (f" [{default}]" if default else "") + ": ").strip() or default


def slug(text):
    return bool(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,38})", text))


def required(prompt):
    while True:
        value = ask(prompt)
        if value:
            return value


def prefixes(owner):
    return (f"git@github.com:{owner}/", f"https://github.com/{owner}/",
            f"ssh://git@github.com/{owner}/")


def normalized(text):
    return "".join(c for c in text if unicodedata.category(c) != "Cf").lower()


def existing(path):
    if path.is_symlink():
        raise RuntimeError(f"Refusing to modify symbolic link: {path}")
    return path.read_bytes() if path.exists() else None


def atomic_write(path, data, mode=0o600):
    fd, tmp = tempfile.mkstemp(prefix=".github-add-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def add_new(path, data):
    # O_EXCL ensures that existing managed profiles are never overwritten.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def config_entries():
    result = run("git", "config", "--includes", "--null", "--get-regexp",
                 r"^(url\.|includeif\.|core\.sshcommand$)", capture=True, check=False)
    if result.returncode not in (0, 1):
        raise RuntimeError("Cannot inspect effective Git configuration: " + result.stderr)
    return [tuple(item.split("\n", 1)) for item in result.stdout.split("\0") if item]


def conflicts(owners, entries):
    for key, value in entries:
        k, v = normalized(key), normalized(value)
        if k == "core.sshcommand":
            raise RuntimeError("A custom core.sshCommand is configured. Review it; "
                               "this additive tool will not remove it.")
        for owner in owners:
            variants = tuple(normalized(p) for p in prefixes(owner))
            alias = f"github-owner-{owner}"
            if k.startswith("url.") and (k.endswith(".insteadof") or k.endswith(".pushinsteadof")):
                if any(v.startswith(p) or v == p.rstrip("/") for p in variants):
                    raise RuntimeError(f"Owner {owner} already has a URL rule: {key} = {value}")
                if f"git@{alias}:" in k:
                    raise RuntimeError(f"SSH alias {alias} is already referenced by a URL rule.")
            if k.startswith("includeif.hasconfig:remote.*.url:"):
                if any(p in k for p in variants) or f"git@{alias}:" in k:
                    raise RuntimeError(f"Owner {owner} already has a conditional Git profile.")


def route_check(owners, name, email):
    for owner in owners:
        alias = f"github-owner-{owner}"
        expected = f"git@{alias}:{owner}/identity-check.git"
        with tempfile.TemporaryDirectory(prefix="github-add-check-") as tmp:
            run("git", "-C", tmp, "init", "-q")
            for prefix in prefixes(owner) + (f"git@{alias}:{owner}/",):
                url = prefix + "identity-check.git"
                run("git", "-C", tmp, "config", "remote.origin.url", url)
                for args in (("remote", "get-url", "origin"),
                             ("remote", "get-url", "--push", "origin")):
                    actual = run("git", "-C", tmp, *args, capture=True).stdout.strip()
                    if actual != expected:
                        raise RuntimeError(f"Unexpected route for {url}: {actual}")
                for field, desired in (("user.name", name), ("user.email", email)):
                    actual = run("git", "-C", tmp, "config", "--get", field,
                                 capture=True).stdout.strip()
                    if actual != desired:
                        raise RuntimeError(f"Unexpected {field} for {owner}: {actual}")
                for var, desired in (("GIT_AUTHOR_IDENT", email), ("GIT_COMMITTER_IDENT", email)):
                    actual = run("git", "-C", tmp, "var", var, capture=True).stdout
                    if f"<{desired}>" not in actual:
                        raise RuntimeError(f"Unexpected {var} for {owner}: {actual.strip()}")
        print(f"  {owner}: fetch, push and commit identity verified")


def main():
    os.umask(0o077)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise RuntimeError("Run this as your normal user, not root or sudo.")
    for tool in ("git", "ssh", "ssh-keygen"):
        if not shutil.which(tool):
            raise RuntimeError(f"Install {tool} first.")
    version = re.search(r"(\d+)\.(\d+)", run("git", "--version", capture=True).stdout)
    if not version or tuple(map(int, version.groups())) < (2, 36):
        raise RuntimeError("Git 2.36 or newer is required.")
    for var in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS",
                "GIT_SSH", "GIT_SSH_COMMAND", "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
                "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"):
        if os.environ.get(var):
            raise RuntimeError(f"{var} is set; review/unset it before running.")
    # Do not read the current repository's local configuration.
    home = Path.home()
    os.chdir(home)
    if run("git", "rev-parse", "--git-dir", capture=True, check=False).returncode == 0:
        raise RuntimeError("Home is inside a Git repository; run from a normal home setup.")
    sshdir = home / ".ssh"
    sshprofiles = sshdir / "github-owners"
    gitprofiles = Path(os.environ.get("XDG_CONFIG_HOME", str(home / ".config"))) / "git" / "github-owners"
    sshconfig, gitconfig = sshdir / "config", home / ".gitconfig"

    print("\nADD ONE GITHUB ACCOUNT — existing identities are not replaced")
    while True:
        login = required("New GitHub login username").lower()
        if slug(login):
            break
        print("Enter a valid GitHub username.")
    while True:
        owners = [x.strip().lower() for x in ask(
            "Repository owners (comma-separated user / organization slugs)", login).split(",")]
        if all(slug(x) for x in owners) and len(set(owners)) == len(owners):
            break
        print("Enter unique valid owner slugs.")
    name = required("Commit author name")
    email = required("Verified GitHub email or account noreply address")
    if not re.fullmatch(r"[^\s<>@]+@[^\s<>@]+", email):
        raise RuntimeError("Enter a valid commit email address.")

    conflicts(owners, config_entries())
    new_profiles = []
    for owner in owners:
        for path in (sshprofiles / f"{owner}.conf", gitprofiles / f"{owner}.conf"):
            if os.path.lexists(path):
                raise RuntimeError(f"Owner already configured: {path}. No changes made.")
            new_profiles.append(path)
        # If an alias already resolves through other SSH files, don't claim it.
        alias = f"github-owner-{owner}"
        result = run("ssh", "-G", alias, capture=True)
        fields = dict(line.split(" ", 1) for line in result.stdout.splitlines() if " " in line)
        if fields.get("hostname") != alias:
            raise RuntimeError(f"Alias already resolves to {fields.get('hostname')}: {alias}")

    key = sshdir / f"id_ed25519_{login}"
    i = 2
    while os.path.lexists(key) or os.path.lexists(str(key) + ".pub"):
        key = sshdir / f"id_ed25519_{login}_{i}"
        i += 1
    print(f"\nNew key: {key}\nNew routes: {', '.join(owners)}")
    print("Existing keys, profiles and routing entries will be preserved.")
    if ask("Continue? Enter yes to apply", "no").lower() not in ("yes", "y"):
        return

    for path in (sshdir, sshprofiles, gitprofiles):
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if stat.S_IMODE(sshdir.stat().st_mode) & 0o077:
        raise RuntimeError("~/.ssh must not expose group/other access. Review permissions first.")
    originals = {p: existing(p) for p in (sshconfig, gitconfig)}
    modes = {p: stat.S_IMODE(p.stat().st_mode) if p.exists() else 0o600 for p in originals}
    backup = gitprofiles.parent / ("github-add-backup-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    backup.mkdir(mode=0o700)
    for p, data in originals.items():
        if data is not None:
            (backup / ("ssh-config" if p == sshconfig else "gitconfig")).write_bytes(data)
    print(f"Configuration backup: {backup}")

    staged = {}
    created = {}
    applied = {}
    try:
        # Generate at a new unique filename. Never delete keys during rollback.
        if os.path.lexists(key) or os.path.lexists(str(key) + ".pub"):
            raise RuntimeError("Selected key path appeared unexpectedly.")
        print("Choose a strong passphrase when prompted.")
        run("ssh-keygen", "-t", "ed25519", "-a", "100", "-C", email, "-f", str(key))
        key.chmod(0o600)

        # Stage additions; preserve all original config bytes.
        directive = b"Include ~/.ssh/github-owners/*.conf"
        prior_ssh = originals[sshconfig] or b""
        # If present anywhere already, keep the file byte-for-byte; verify active later.
        if not any(line.strip().lower() == directive.lower() for line in prior_ssh.splitlines()):
            staged[sshconfig] = directive + b"\n" + prior_ssh
        with tempfile.TemporaryDirectory(prefix="github-add-stage-") as tmp:
            staged_git = Path(tmp) / "gitconfig"
            prior_git = originals[gitconfig] or b""
            # Append separately generated fragments. Never rewrite original entries.
            fragment = Path(tmp) / "fragment"
            for owner in owners:
                alias = f"github-owner-{owner}"
                sshprofile = sshprofiles / f"{owner}.conf"
                gitprofile = gitprofiles / f"{owner}.conf"
                body = (f"Host {alias}\n    HostName github.com\n    User git\n"
                        f"    IdentityFile ~/.ssh/{key.name}\n    IdentitiesOnly yes\n"
                        "    AddKeysToAgent yes\n    ControlMaster no\n    ControlPath none\n").encode()
                profile_tmp = Path(tmp) / "identity"
                if profile_tmp.exists():
                    profile_tmp.unlink()
                run("git", "config", "--file", str(profile_tmp), "user.name", name)
                run("git", "config", "--file", str(profile_tmp), "user.email", email)
                add_new(sshprofile, body)
                created[sshprofile] = body
                body = profile_tmp.read_bytes()
                add_new(gitprofile, body)
                created[gitprofile] = body
                target = f"git@{alias}:{owner}/"
                for source in prefixes(owner):
                    run("git", "config", "--file", str(fragment), "--add",
                        f"url.{target}.insteadOf", source)
                    run("git", "config", "--file", str(fragment), "--add",
                        f"includeIf.hasconfig:remote.*.url:{source}**.path", str(gitprofile))
                run("git", "config", "--file", str(fragment), "--add",
                    f"includeIf.hasconfig:remote.*.url:{target}**.path", str(gitprofile))
            staged[gitconfig] = prior_git + (b"\n" if prior_git and not prior_git.endswith(b"\n") else b"") + fragment.read_bytes()

        for path, body in staged.items():
            if existing(path) != originals[path]:
                raise RuntimeError(f"Concurrent change detected: {path}; refusing overwrite.")
            atomic_write(path, body, modes[path])
            applied[path] = body
        for owner in owners:
            alias = f"github-owner-{owner}"
            result = run("ssh", "-G", alias, capture=True)
            pairs = [line.split(" ", 1) for line in result.stdout.splitlines() if " " in line]
            fields = dict(pairs)
            identities = {Path(value).expanduser() for field, value in pairs if field == "identityfile"}
            if (fields.get("hostname") != "github.com" or fields.get("user") != "git"
                    or fields.get("identitiesonly") != "yes" or identities != {key}):
                raise RuntimeError(f"Conflicting SSH rules for {alias}: {identities}")
        route_check(owners, name, email)
    except (Exception, KeyboardInterrupt):
        print("Setup stopped; rolling back only this run's configuration additions.", file=sys.stderr)
        for path, body in reversed(list(applied.items())):
            if existing(path) == body:
                if originals[path] is None:
                    path.unlink()
                else:
                    atomic_write(path, originals[path], modes[path])
            else:
                print(f"Concurrent edit retained; review backup for {path}", file=sys.stderr)
        for path, body in created.items():
            if existing(path) == body:
                path.unlink()
            else:
                print(f"Changed profile retained: {path}", file=sys.stderr)
        print(f"The generated key, if any, was retained: {key}", file=sys.stderr)
        raise

    print("\nLocal setup complete. Register this PUBLIC key with GitHub:")
    print(Path(str(key) + ".pub").read_text().strip())
    print("https://github.com/settings/ssh/new")
    print(f"Sign in as {login}, select Authentication Key, and authorize SSO if needed.")
    print("Verify GitHub's published host fingerprint before accepting an unfamiliar host key.")
    if ask("Registered and ready to test? Enter yes", "no").lower() in ("yes", "y"):
        for owner in owners:
            print(f"Expected greeting: Hi {login}! (GitHub normally returns exit status 1.)")
            run("ssh", "-T", f"git@github-owner-{owner}", check=False)
    else:
        for owner in owners:
            print(f"Test later: ssh -T git@github-owner-{owner}")
    print(f"Clone normally: git clone git@github.com:{owners[0]}/YOUR-REPOSITORY.git")
    print("Confirm the greeting and repository permissions before pushing.")


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as exc:
        print(f"\nSetup stopped: {exc}", file=sys.stderr)
        sys.exit(1)
