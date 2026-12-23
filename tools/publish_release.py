"""Pure-Python GitHub Release publisher for KotOR: Unscripted (`KennyG1990/kotor-unscripted`).

Replaces Windows `gh.exe` CLI usage (which suffers from schannel/x509 trust failures behind
corporate/custom roots) with Python `urllib.request` REST calls + `git -c http.sslBackend=openssl`.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
from urllib.parse import quote
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPO = 'KennyG1990/kotor-unscripted'
TAG_RE = re.compile(r'^v\d+\.\d+\.\d+(?:[-.][A-Za-z0-9.]+)?$')
REPO_RE = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')
USER_AGENT = 'kotor-unscripted-release-publisher/1.0'


def validate_tag(tag: str) -> str:
    cleaned = str(tag or '').strip()
    if not TAG_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid release tag '{cleaned}'. Expected format like v0.7.0 or v0.8.0-rc1.")
    return cleaned


def validate_repo(repo: str) -> str:
    cleaned = str(repo or '').strip()
    if not REPO_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid GitHub repository slug '{cleaned}'. Expected '<owner>/<repo>'.")
    return cleaned


def resolve_github_token(*, env=None, runner=None) -> str:
    env_map = env if env is not None else os.environ
    for key in ('GITHUB_TOKEN', 'GH_TOKEN'):
        val = str(env_map.get(key) or '').strip()
        if val:
            return val
    run_fn = runner or subprocess.run
    proc = run_fn(
        ['git', 'credential', 'fill'],
        input='protocol=https\nhost=github.com\n\n',
        text=True,
        capture_output=True,
        timeout=15.0,
    )
    if proc.returncode == 0:
        for line in (proc.stdout or '').splitlines():
            if line.startswith('password='):
                pw = line.split('=', 1)[1].strip()
                if pw:
                    return pw
    raise RuntimeError('missing_github_token')


def collect_release_assets(out_dir: Path, tag: str) -> list:
    out_path = Path(out_dir)
    setup_exe = out_path / f'KotOR-Unscripted-Setup-{tag}.exe'
    zip_file = out_path / f'KotOR-Unscripted-{tag}.zip'
    sources_dir = out_path / f'KotOR-Unscripted-{tag}-sources'
    missing = [str(p) for p in (setup_exe, zip_file) if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"Expected release artifact(s) missing: {', '.join(missing)}")
    assets = [setup_exe, zip_file]
    if sources_dir.is_dir():
        for src_file in sorted(p for p in sources_dir.iterdir() if p.is_file()):
            assets.append(src_file)
    return assets


def github_api_json(method: str, url: str, token: str, payload=None, *, opener=urllib.request.urlopen, timeout: float = 30.0):
    data = None
    headers = {
        'Accept': 'application/vnd.github+json',
        'Authorization': f'Bearer {token}',
        'User-Agent': USER_AGENT,
        'X-GitHub-Api-Version': '2022-11-28',
    }
    if payload is not None:
        data = json.dumps(payload).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace').strip()
            body = json.loads(raw) if raw else {}
            return int(getattr(resp, 'status', 200)), body
    except urllib.error.HTTPError as exc:
        err_raw = exc.read().decode('utf-8', errors='replace').strip()
        try:
            err_body = json.loads(err_raw) if err_raw else {}
        except ValueError:
            err_body = {'message': err_raw[:300]}
        if exc.code == 404:
            return 404, err_body
        raise RuntimeError(f"GitHub API {method} {url} failed ({exc.code}): {err_body.get('message', err_raw[:200])}") from exc


def upload_release_asset(
    release_id: int,
    repo: str,
    asset_path: Path,
    token: str,
    *,
    upload_base: str = 'https://uploads.github.com',
    opener=urllib.request.urlopen,
    timeout: float = 300.0,
) -> dict:
    blob = Path(asset_path).read_bytes()
    url = f"{upload_base.rstrip('/')}/repos/{repo}/releases/{int(release_id)}/assets?name={quote(Path(asset_path).name)}"
    req = urllib.request.Request(
        url,
        data=blob,
        headers={
            'Accept': 'application/vnd.github+json',
            'Authorization': f'Bearer {token}',
            'User-Agent': USER_AGENT,
            'X-GitHub-Api-Version': '2022-11-28',
            'Content-Type': 'application/octet-stream',
            'Content-Length': str(len(blob)),
        },
        method='POST',
    )
    try:
        with opener(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace').strip()
            return json.loads(raw) if raw else {'name': Path(asset_path).name, 'size': len(blob)}
    except urllib.error.HTTPError as exc:
        err_raw = exc.read().decode('utf-8', errors='replace').strip()
        raise RuntimeError(f"Asset upload failed for {Path(asset_path).name} ({exc.code}): {err_raw[:200]}") from exc


def upsert_release_and_assets(
    *,
    repo: str,
    tag: str,
    title: str,
    notes: str,
    assets: list,
    token: str,
    prerelease: bool = False,
    target_commitish: str = 'main',
    api_base: str = 'https://api.github.com',
    upload_base: str = 'https://uploads.github.com',
    opener=urllib.request.urlopen,
) -> dict:
    repo = validate_repo(repo)
    tag = validate_tag(tag)
    api_root = api_base.rstrip('/')
    payload = {
        'tag_name': tag,
        'target_commitish': target_commitish,
        'name': title,
        'body': notes,
        'draft': False,
        'prerelease': bool(prerelease),
        'make_latest': 'false' if prerelease else 'true',
    }
    status, existing = github_api_json(
        'GET',
        f"{api_root}/repos/{repo}/releases/tags/{quote(tag)}",
        token,
        opener=opener,
    )
    if status == 404:
        _, release = github_api_json(
            'POST',
            f"{api_root}/repos/{repo}/releases",
            token,
            payload=payload,
            opener=opener,
        )
    else:
        rel_id = int(existing['id'])
        _, release = github_api_json(
            'PATCH',
            f"{api_root}/repos/{repo}/releases/{rel_id}",
            token,
            payload=payload,
            opener=opener,
        )

    rel_id = int(release['id'])
    existing_by_name = {
        str(item.get('name') or ''): int(item['id'])
        for item in (release.get('assets') or [])
        if item.get('id') and item.get('name')
    }
    uploaded = []
    for asset_path in assets:
        p = Path(asset_path)
        if p.name in existing_by_name:
            github_api_json(
                'DELETE',
                f"{api_root}/repos/{repo}/releases/assets/{existing_by_name[p.name]}",
                token,
                opener=opener,
            )
        res = upload_release_asset(
            rel_id,
            repo,
            p,
            token,
            upload_base=upload_base,
            opener=opener,
        )
        uploaded.append({'name': p.name, 'size': p.stat().st_size, 'id': res.get('id')})
    return {
        'ok': True,
        'repo': repo,
        'release_id': rel_id,
        'tag_name': tag,
        'prerelease': bool(prerelease),
        'html_url': str(release.get('html_url') or f'https://github.com/{repo}/releases/tag/{tag}'),
        'uploaded_assets': uploaded,
    }


def _run_git(repo_dir: Path, *args: str, check: bool = True):
    return subprocess.run(
        ['git', '-C', str(repo_dir), '-c', 'http.sslBackend=openssl', *args],
        text=True,
        encoding='utf-8',
        errors='replace',
        capture_output=True,
        check=check,
    )


def _candidate_commit(repo_dir, *, require_main):
    head = _run_git(repo_dir, 'rev-parse', 'HEAD').stdout.strip()
    if not re.fullmatch(r'[0-9a-f]{40}', head):
        raise ValueError('Expected a full checkout commit.')
    if require_main:
        main = _run_git(repo_dir, 'rev-parse', '--verify', 'refs/heads/main').stdout.strip()
        if main != head:
            raise ValueError('Release checkout and local main must point to the same commit.')
    return head


def publish(args) -> int:
    tag = validate_tag(args.tag)
    repo = validate_repo(args.repo)
    title = str(args.title or f'KotOR: Unscripted {tag}').strip()
    notes = str(
        args.notes
        or f'Automated monorepo release {tag} with self-updating Windows installer '
        f'(KotOR-Unscripted-Setup-{tag}.exe), portable ZIP, and LGPL sources.'
    ).strip()
    repo_dir = Path(args.repo_dir).resolve()
    out_dir = Path(args.out).resolve()
    setup_exe = out_dir / f'KotOR-Unscripted-Setup-{tag}.exe'
    zip_file = out_dir / f'KotOR-Unscripted-{tag}.zip'
    sources_dir = out_dir / f'KotOR-Unscripted-{tag}-sources'

    if args.dry_run:
        print(f"[DRY-RUN] Release pipeline for {repo} tag {tag} ({title}, prerelease={bool(args.prerelease)}):")
        if not args.skip_package:
            print(f"  1. Package: {sys.executable} tools/package.py --version {tag} --release-tag {tag} --out {out_dir}")
        else:
            print("  1. Package: skipped (--skip-package)")
        if not args.skip_push:
            print(f"  2. Git Tag & Push: git -C {repo_dir} -c http.sslBackend=openssl push origin main refs/tags/{tag}")
        else:
            print("  2. Git Tag & Push: skipped (--skip-push)")
        print(f"  3. GitHub Release REST API: upsert {tag} (make_latest={'false' if args.prerelease else 'true'}) + upload {setup_exe.name}, {zip_file.name}, {sources_dir.name}/*")
        return 0

    head_sha = _candidate_commit(repo_dir, require_main=not args.skip_push)

    def require_same_checkout():
        if _candidate_commit(repo_dir, require_main=not args.skip_push) != head_sha:
            raise ValueError('Checkout changed during release preparation. Recheck the candidate.')

    token = resolve_github_token()

    if not args.skip_push:
        if not args.allow_dirty:
            st = _run_git(repo_dir, 'status', '--porcelain', '--untracked-files=no').stdout.strip()
            if st:
                raise RuntimeError(f"Repository has uncommitted tracked changes:\n{st}")
        ls = _run_git(repo_dir, 'ls-remote', 'origin', 'refs/heads/main').stdout.strip()
        if ls:
            remote_sha = ls.split()[0]
            if re.fullmatch(r'[0-9a-fA-F]{40}', remote_sha):
                _run_git(repo_dir, 'fetch', 'origin', 'main')
                anc = _run_git(repo_dir, 'merge-base', '--is-ancestor', remote_sha, 'main', check=False)
                if anc.returncode != 0:
                    raise RuntimeError(
                        f"Remote origin/main ({remote_sha}) has commits not merged into local main."
                    )

    if not args.skip_package:
        print(f"[1/3] Building package & Setup EXE for {tag} (commit {head_sha[:7]})...")
        pkg_cmd = [
            sys.executable,
            str(repo_dir / 'tools' / 'package.py'),
            '--version', tag,
            '--release-tag', tag,
            '--lab-commit', head_sha,
            '--out', str(out_dir),
        ]
        require_same_checkout()
        subprocess.run(pkg_cmd, cwd=str(repo_dir), check=True)

    if __name__ == '__main__' and not __package__:
        from package_pair import check_pair
    else:
        from tools.package_pair import check_pair

    assets = collect_release_assets(out_dir, tag)
    check_pair(setup_exe, zip_file, tag, head_sha)
    require_same_checkout()

    if not args.skip_push:
        print(f"[2/3] Tagging {tag} on main and pushing to origin...")
        _run_git(repo_dir, 'tag', '-f', tag, head_sha)
        require_same_checkout()
        _run_git(repo_dir, 'push', 'origin', 'main', f'refs/tags/{tag}', '--force-with-lease')

    print(f"[3/3] Publishing GitHub Release {tag} to {repo} ({len(assets)} assets)...")
    result = upsert_release_and_assets(
        repo=repo,
        tag=tag,
        title=title,
        notes=notes,
        assets=assets,
        token=token,
        prerelease=bool(args.prerelease),
    )
    print(f"DONE: {result['html_url']} (assets={len(result['uploaded_assets'])}, prerelease={result['prerelease']})")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Publish KotOR: Unscripted package and GitHub Release via REST API.')
    parser.add_argument('--tag', required=True, help='Release tag such as v0.7.0 or v0.8.0-rc1')
    parser.add_argument('--title', default='', help='Release display title')
    parser.add_argument('--notes', default='', help='Release notes body')
    parser.add_argument('--repo', default=DEFAULT_REPO, help=f'Target GitHub repo slug (default: {DEFAULT_REPO})')
    parser.add_argument('--repo-dir', default=str(ROOT), help='Local monorepo root path')
    parser.add_argument('--out', default=str(ROOT / 'dist'), help='Package output directory')
    parser.add_argument('--prerelease', action='store_true', help='Mark release as pre-release instead of Latest')
    parser.add_argument('--skip-package', action='store_true', help='Reuse existing dist artifacts for --tag')
    parser.add_argument('--skip-push', action='store_true', help='Do not tag or push git commits')
    parser.add_argument('--allow-dirty', action='store_true', help='Allow dirty tracked files during push check')
    parser.add_argument('--dry-run', action='store_true', help='Print planned release commands and exit 0')
    args = parser.parse_args(argv)
    return publish(args)


if __name__ == '__main__':
    sys.exit(main())
