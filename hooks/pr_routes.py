import json
import os
import re

from shell_commands import Unparsed, commands

MOVES_HEAD = ('add', 'am', 'checkout', 'cherry-pick', 'commit', 'merge', 'pull', 'rebase', 'reset', 'revert', 'switch')
PULLS = re.compile(r'(?:^|/)(?:repos|repositories)/(\S+)/pulls/?(?:\?.*)?$')
MUTATION = re.compile(r'\b(createPullRequest|markPullRequestReadyForReview)\b')
LOOKS_LIKE_PR = re.compile(r'\b(gh|hub)\b.*\b(pr|stack|pull-request)\b.*\b(create|new|ready|submit|pull-request)\b|/pulls\b|' + MUTATION.pattern, re.S)
CURL_SENDS = re.compile(r' (-[A-Za-z]*(d|X ?[\'"]?POST)|--data|--json|--request[ =]POST|--post|--method[ =]POST)')
REPO = {'R': 'repo'}
VALUES = {
    'create': dict(REPO, a='assignee', B='base', b='body', F='body-file', H='head', l='label', m='milestone', p='project', r='reviewer',
                   T='template', t='title', _='recover'),
    'ready': REPO,
    'api': {'f': 'raw-field', 'F': 'field', 'H': 'header', 'q': 'jq', 'X': 'method', 'p': 'preview', 't': 'template',
            '_': 'input', '__': 'hostname', '___': 'cache'}}
USE_INSTEAD = 'Use gh pr create, or gh api repos/OWNER/REPO/pulls with -f head= and -f base=.'


class Refusal(Exception):
    pass


def parse(words, values):
    given, flags, i = [], {}, 0
    long_names = set(values.values())
    while i < len(words):
        word = words[i]
        i += 1
        if word == '--':
            given += words[i:]
            break
        if word.startswith('--'):
            name, eq, value = word[2:].partition('=')
            if name in long_names and not eq:
                value = ''.join(words[i:i + 1])
                i += 1
            flags.setdefault(name, []).append(value)
        elif word.startswith('-') and len(word) > 1:
            for at, short in enumerate(word[1:], 2):
                if short not in values:
                    value = word[at + 1:] if word[at:at + 1] == '=' else ''
                    flags.setdefault(short, []).append(value)
                    if word[at:at + 1] == '=':
                        break
                    continue
                value = word[at:]
                if not value:
                    value = ''.join(words[i:i + 1])
                    i += 1
                flags.setdefault(values[short], []).append(value[1:] if value.startswith('=') else value)
                break
        else:
            given.append(word)
    return given, flags


def on(flags, *names):
    return any(flags[n][-1].lower() in ('', '1', 't', 'true') for n in names if n in flags)


def request(cwd, base=None, head=None, repo=None, number=None, pushed=False):
    for name in (base, head):
        if name and '$' in name:
            raise Refusal('PR gate: it cannot tell what %s stands for. Write the branch names out.' % name)
    if repo:
        repo = None if re.search(r'[${}]', repo) else '/'.join(repo.split('/')[-2:])
    return dict(cwd=cwd, base=base, head=head, repo=repo, number=number, pushed=pushed)


def read(cwd, name):
    try:
        with open(os.path.join(cwd or '', name), errors='replace') as f:
            return f.read()
    except OSError:
        return None


def from_api(cwd, words, command):
    given, flags = parse(words, VALUES['api'])
    endpoint = given[0] if given else ''
    fields = dict(f.partition('=')[::2] for f in flags.get('raw-field', []) + flags.get('field', []))
    source = flags.get('input', [None])[-1]
    body = read(cwd, source) if source else None
    if endpoint == 'graphql':
        sent = [command, body or ''] + [read(cwd, v[1:]) or '' for v in fields.values() if v.startswith('@')]
        if any(MUTATION.search(text) for text in sent) or source and body is None:
            raise Refusal('PR gate: it cannot read the branches from this GraphQL call. ' + USE_INSTEAD)
        return None
    if source:
        try:
            fields.update(json.loads(body or ''))
        except (TypeError, ValueError):
            fields = {}
    pulls = PULLS.search(endpoint)
    if not pulls and not ('$' in endpoint and 'head' in fields and 'base' in fields):
        return None
    method = flags.get('method', ['POST' if fields or source else 'GET'])[-1]
    if method.upper() == 'GET':
        return None
    if not fields.get('head') or not fields.get('base'):
        raise Refusal('PR gate: name the branches with -f head= and -f base=, so it can check the change.')
    return request(cwd, fields['base'], fields['head'], pulls and pulls[1], pushed=True)


def from_gh(cwd, words, command):
    repo, start, names = None, 1, []
    while start < len(words) and len(names) < 2:
        if not words[start].startswith('-'):
            names.append(words[start])
            start += 1
            if names == ['api']:
                break
            continue
        _, flags = parse(words[start:start + 2], REPO)
        repo = flags.get('repo', [repo])[-1]
        start += 2 if words[start] in ('-R', '--repo') else 1
    rest = words[start:]
    if names[:1] == ['api']:
        return from_api(cwd, rest, command)
    if names[:1] == ['pr'] and names[1:] and '$' in names[1]:
        raise Refusal('PR gate: it cannot tell what gh pr %s does. Write the command out.' % names[1])
    creates = names in (['pr', 'create'], ['pr', 'new'], ['stack', 'submit'])
    if not creates and names != ['pr', 'ready']:
        return None
    given, flags = parse(rest, VALUES['create' if creates else 'ready'])
    if on(flags, 'help', 'h', 'undo'):
        return None
    repo = flags.get('repo', [repo])[-1]
    if creates:
        head = flags.get('head', [None])[-1]
        return request(cwd, flags.get('base', [None])[-1], head, repo, pushed=bool(head))
    target = given[0] if given else None
    number = re.match(r'(?:https?://[^/]+/([^/]+/[^/]+)/pull/(\d+)(?:[/?#].*)?|#?(\d+))$', target or '')
    if number:
        return request(cwd, repo=number[1] or repo, number=number[2] or number[3], pushed=True)
    return request(cwd, head=target, repo=repo, pushed=True)


def from_shell(command, cwd):
    try:
        found = list(commands(command, cwd))
    except Unparsed as error:
        if LOOKS_LIKE_PR.search(command):
            raise Refusal('PR gate: it cannot read this command (%s). Open the pull request in a command of its own.' % error)
        return
    moved = pushed = False
    for folder, words in found:
        if words[0] == 'git':
            verb = next((w for i, w in enumerate(words[1:], 1) if not w.startswith('-') and words[i - 1] not in ('-C', '-c')), '')
            moved, pushed = moved or verb in MOVES_HEAD, pushed or verb == 'push'
        text = ' '.join(words)
        sends = words[0] in ('curl', 'wget') and (
            MUTATION.search(text) or any(PULLS.search(w) for w in words) and CURL_SENDS.search(text))
        if sends or words[:2] == ['hub', 'pull-request']:
            raise Refusal('PR gate: it cannot read the branches from this command. ' + USE_INSTEAD)
        wanted = from_gh(folder, words, command) if words[0] == 'gh' else None
        if wanted:
            if moved or pushed and wanted['pushed']:
                raise Refusal('PR gate: this command changes the branch before it opens the pull request, so what it opens cannot be '
                              'checked yet. Run the git part first, then open the pull request in a call of its own.')
            yield wanted


def from_mcp(tool, fields, cwd):
    repo = '%s/%s' % (fields.get('owner'), fields.get('repo'))
    if '__update' in tool:
        if fields.get('draft') is not False:
            return
        number = next((fields[k] for k in ('pullNumber', 'pull_number', 'number') if k in fields), None)
        if not re.match(r'\d+$', str(number)):
            raise Refusal('PR gate: cannot tell which pull request %s marks ready.' % tool)
        yield request(cwd, fields.get('base'), repo=repo, number=str(number), pushed=True)
        return
    if not fields.get('head') or not fields.get('base'):
        raise Refusal('PR gate: %s must name the head and base branches, so the change can be checked.' % tool)
    yield request(cwd, fields['base'], fields['head'], repo, pushed=True)
