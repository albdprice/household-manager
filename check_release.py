"""Validate the complete Git index, including files staged with --force."""
import argparse
from pathlib import Path
import re
import subprocess


def git(*args):
    return subprocess.check_output(['git', *args])


def verify_index():
    approved = {line[2:] for line in git('show', ':.gitignore').decode().splitlines()
                if line.startswith('!/') and not line.endswith('/')}
    patterns = {
        'local home directory': r'(?:/Users/|/home/|[A-Z]:\\Users\\)[^/\s|]+[/\\]',
        'access token': r'(?:gh[pousr]_|github_pat_|sk-[a-zA-Z0-9_-]{6})[a-zA-Z0-9_-]{20,}',
        'private key': r'-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----',
        'personal email': r'\b[\w.+-]+@(?!example\.(?:com|org|invalid)\b)[\w.-]+\.[a-z]{2,}\b',
        'sensitive URL': r'https?://[^\s/]+:[^\s/]+@|https?://docs\.google\.com/\S+/d/[\w-]{20}',
    }
    forbidden = re.compile(r'(?:^|/)(?:private_|\.env|\.backups|\.connections)|\.(?:xlsx?|csv|json|sql(?:ite3?)?|db|log|zip|tgz|pdf|dmg|pem|ics|jpe?g|png)$', re.I)
    errors = []
    found = set()
    for row in git('ls-files', '--stage', '-z').split(b'\0'):
        if not row:
            continue
        info, name = row.decode().split('\t', 1)
        mode, oid, stage = info.split()
        found.add(name)
        if (mode not in ('100644', '100755') or stage != '0' or name not in approved or
                forbidden.search(name) or (name.endswith('.html') and name != 'monthly.html')):
            errors.append('Unapproved path or file type — '+name)
            continue
        data = git('cat-file', 'blob', oid)
        if b'\0' in data or len(data) > 512000:
            errors.append('Binary or oversized file — '+name)
            continue
        for label, rule in patterns.items():
            if re.search(rule, data.decode(), re.I):
                errors.append(label+' — '+name)
    if approved != found:
        errors.append('The index and approved file list differ.')
    if errors:
        raise SystemExit('\n'.join(errors))
    print(f'Checked {len(found)} approved text files in the Git index.')


def compare_install(folder):
    """Compare only the installer manifest. Never inspect local settings or records."""
    from setup_household import CODE, LAUNCHERS
    source = Path(__file__).resolve().parent
    if not folder.is_dir() or folder.resolve() == source:
        raise ValueError('Choose a separate installed household directory.')
    problems = []
    for name in sorted(CODE + LAUNCHERS):
        if Path(name).name != name or name.startswith('.') or name.startswith('private_'):
            raise ValueError('Unsafe path in the installer manifest.')
        reference, installed = source / name, folder / name
        if installed.is_symlink() or not installed.is_file():
            problems.append('Missing or redirected file — '+name)
        elif installed.read_bytes() != reference.read_bytes():
            problems.append('Content differs — '+name)
        elif name in LAUNCHERS and not installed.stat().st_mode & 0o100:
            problems.append('Launcher is not executable — '+name)
    return problems


def check_install(folder):
    root = Path(__file__).resolve().parent
    if Path.cwd().resolve() != root:
        raise SystemExit('Run the check from the source checkout.')
    if git('status','--porcelain','--untracked-files=no'):
        raise SystemExit('Review the source changes before comparing the installation.')
    revision = git('rev-parse','--short','HEAD').decode().strip()
    issues = compare_install(folder)
    if issues:
        raise SystemExit('\n'.join(issues))
    print('All installed software and launchers match commit '+revision+'.')
    tracking = git('for-each-ref','--format=%(upstream:short)','refs/heads/'+
                   git('branch','--show-current').decode().strip()).decode().strip()
    if tracking:
        if git('rev-parse','HEAD') != git('rev-parse',tracking):
            raise SystemExit('The checkout differs from the last fetched '+tracking+'.')
        print('Matches the last fetched '+tracking+'. No network request was made.')
    else:
        print('No upstream branch is configured. Comparison was local only.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installation', type=Path, help='Also check an installed copy, read-only')
    args = parser.parse_args()
    verify_index()
    if args.installation is not None:
        check_install(args.installation.expanduser())
