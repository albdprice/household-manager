"""Validate the complete Git index, including files staged with --force."""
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


if __name__ == '__main__':
    verify_index()
