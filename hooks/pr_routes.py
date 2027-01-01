import os
import re
import shlex

OPENS = re.compile(r'\bgh\s+(pr\s+(create|new|ready)|stack\s+submit)\b')
QUOTED = re.compile(r'\$\(\s*' + OPENS.pattern)
HEREDOC = re.compile(r'''<<-?\s*(['"]?)(\w+)\1(.*?)\n.*?^\s*\2$''', re.M | re.S)
MOVES_HEAD = ('add', 'am', 'checkout', 'cherry-pick', 'commit', 'merge', 'pull', 'rebase', 'reset', 'revert', 'switch')
SEPARATORS = ';&|()`\n'
UNNUMBERED = 'PR gate: name the pull request by number, not a variable, so it can look up the branches.'
FIELDS = ('-f', '-F', '--field', '--raw-field')


class Refusal(Exception):
    pass


def option(words, *names):
    for i, word in enumerate(words):
        name, eq, value = word.partition('=')
        if name in names:
            return value if eq else ''.join(words[i + 1:i + 2])
    return None


def without(words, *names):
    kept, skip = [], False
    for word in words:
        if not skip and word.partition('=')[0] not in names:
            kept.append(word)
        skip = not skip and word in names
    return kept


def simple_commands(command, cwd):
    lexer = shlex.shlex(HEREDOC.sub(r'\3', command).replace('\\\n', ' '), posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = ' \t\r', True, ''
    words, folders = [], [cwd]
    for token in [*lexer, '\n']:
        if QUOTED.search(token):
            raise ValueError('it is inside a quoted substitution')
        if not token or token.strip(SEPARATORS):
            words.append(token)
            continue
        while words and re.match(r'\w+=', words[0]):
            words = words[1:]
        if words[:1] == ['cd'] and len(words) > 1:
            folders[-1] = os.path.normpath(os.path.join(folders[-1], os.path.expanduser(words[1])))
        if words:
            yield folders[-1], words
        words = []
        for mark in token:
            if mark == '(':
                folders.append(folders[-1])
            elif mark == ')' and len(folders) > 1:
                folders.pop()


def request(cwd, base=None, head=None, repo=None, number=None):
    for name in (base, head):
        if name and '$' in name:
            raise Refusal('PR gate: it cannot tell what %s stands for. Write the branch names out.' % name)
    if repo and re.search(r'[${}]', repo):
        repo = None
    return dict(cwd=cwd, base=base, head=head, repo=repo, number=number)


def from_api(cwd, words):
    pulls = next(filter(None, (re.search(r'(?:^|/)repos/(.+)/pulls(?:/([^/]+)/ccr/ready_for_review)?/?$', w) for w in words)), None)
    if pulls and pulls[2]:
        if not pulls[2].isdigit():
            raise Refusal(UNNUMBERED)
        return request(cwd, repo=pulls[1], number=pulls[2])
    fields = dict(words[i + 1].partition('=')[::2] for i, w in enumerate(words[:-1]) if w in FIELDS)
    if not pulls or not (fields or '--input' in words) or option(words, '-X', '--method') == 'GET':
        return None
    if not fields.get('head') or not fields.get('base'):
        raise Refusal('PR gate: name the branches with -f head= and -f base=, so it can check the change.')
    return request(cwd, fields['base'], fields['head'], pulls[1])


def from_gh(cwd, words):
    repo = option(words, '-R', '--repo')
    words = without(words, '-R', '--repo')
    if '--help' in words or '-h' in words:
        return None
    if words[1:2] == ['api']:
        return from_api(cwd, words)
    if words[1:3] in (['pr', 'create'], ['pr', 'new'], ['stack', 'submit']):
        return request(cwd, option(words, '--base', '-B'), option(words, '--head', '-H'), repo)
    if words[1:3] == ['pr', 'ready'] and '--undo' not in words:
        found = next(filter(None, (re.fullmatch(r'(?:https://[^/]+/([^/]+/[^/]+)/pull/)?(\d+)', w) for w in words[3:])), None)
        if not found:
            raise Refusal(UNNUMBERED)
        return request(cwd, repo=found[1] or repo, number=found[2])
    return None


def from_shell(command, cwd):
    try:
        found = list(simple_commands(command, cwd))
    except ValueError as error:
        if OPENS.search(command):
            raise Refusal('PR gate: it cannot read this command (%s). Open the pull request in a plain command of its own.' % error)
        return
    moved = pushed = False
    for folder, words in found:
        if words[0] == 'git':
            verb = ''.join(without(words, '-C', '-c')[1:2])
            moved, pushed = moved or verb in MOVES_HEAD, pushed or verb == 'push'
        wanted = from_gh(folder, words) if words[0] == 'gh' else None
        if wanted:
            if moved or pushed and (wanted['head'] or wanted['number']):
                raise Refusal('PR gate: this command changes the branch before it opens the pull request, so what it opens cannot be '
                              'checked yet. Run the git part first, then open the pull request in a call of its own.')
            yield wanted


def from_mcp(tool, fields, cwd):
    repo = '%s/%s' % (fields.get('owner'), fields.get('repo'))
    if '__update' in tool:
        if fields.get('draft') is not False:
            return
        number = next((fields[k] for k in ('pullNumber', 'pull_number', 'number') if k in fields), None)
        if not number:
            raise Refusal('PR gate: cannot tell which pull request %s marks ready.' % tool)
        yield request(cwd, fields.get('base'), repo=repo, number=str(number))
        return
    if not fields.get('head') or not fields.get('base'):
        raise Refusal('PR gate: %s must name the head and base branches, so the change can be checked.' % tool)
    yield request(cwd, fields['base'], fields['head'], repo)
