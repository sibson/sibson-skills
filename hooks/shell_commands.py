import os
import re

SHELLS = ('sh', 'bash', 'zsh', 'dash')
KEYWORDS = ('if', 'then', 'elif', 'else', 'do', 'while', 'until', '!', '{', 'time')
WRAPPERS = ('env', 'command', 'builtin', 'exec', 'nohup', 'nice', 'timeout', 'gtimeout', 'sudo', 'xargs', 'caffeinate', 'stdbuf')
OPENERS = ('gh', 'hub', 'curl', 'wget', 'eval') + SHELLS


ESCAPES = {'n': '\n', 't': '\t', 'r': '\r'}


class Unparsed(Exception):
    pass


class Parser:
    def __init__(self, text):
        self.text, self.at = text, 0

    def until(self, stop):
        end = self.text.find(stop, self.at)
        if end < 0:
            raise Unparsed('unbalanced quoting')
        found, self.at = self.text[self.at:end], end + len(stop)
        return found

    def backticks(self):
        start = self.at
        while self.at < len(self.text):
            if self.text[self.at] == '\\':
                self.at += 2
            elif self.text[self.at] == '`':
                inner = self.text[start:self.at]
                self.at += 1
                return Parser(re.sub(r'\\([\\`$])', r'\1', inner)).items()
            else:
                self.at += 1
        raise Unparsed('unbalanced quoting')

    def substitution(self):
        if self.text.startswith('$(', self.at):
            self.at += 2
            return ['(', *self.items(nested=True), ')']
        if self.text.startswith('`', self.at):
            self.at += 1
            return ['(', *self.backticks(), ')']
        return None

    def ansi(self):
        start = self.at = self.at + 1
        while self.at < len(self.text):
            if self.text[self.at] == "'":
                self.at += 1
                found = self.text[start:self.at - 1]
                if re.search(r'''\\[^\\'"ntr]''', re.sub(r'\\\\', '', found)):
                    raise Unparsed('an escape it does not know')
                return re.sub(r'\\(.)', lambda m: ESCAPES.get(m[1], m[1]), found, flags=re.S)
            self.at += 2 if self.text[self.at] == '\\' else 1
        raise Unparsed('unbalanced quoting')

    def double(self, items):
        word = ''
        while self.at < len(self.text):
            inner = self.substitution()
            if inner:
                items += inner
                word += '$'
                continue
            c = self.text[self.at]
            self.at += 1
            if c == '"':
                return word
            if c == '\\' and self.text[self.at:self.at + 1] in ('$', '`', '"', '\\', '\n'):
                c = self.text[self.at].replace('\n', '')
                self.at += 1
            word += c
        raise Unparsed('unbalanced quoting')

    def heredoc(self, delimiter, tabs):
        lines = []
        while self.at < len(self.text):
            line, _, _ = self.text[self.at:].partition('\n')
            self.at += len(line) + 1
            if (line.lstrip('\t') if tabs else line) == delimiter:
                break
            lines.append(line)
        return '\n'.join(lines)

    def items(self, nested=False):
        items, words, word, pending, depth, target = [], [], None, [], 0, False

        def end_word():
            nonlocal word, target
            if word is not None:
                if not target:
                    words.append(word)
                target = False
            word = None

        def end_command():
            nonlocal words, target
            end_word()
            target = False
            if words:
                items.append(words)
            words = []

        while self.at < len(self.text):
            inner = self.substitution()
            if inner:
                items += inner
                word = (word or '') + '$'
                continue
            c = self.text[self.at]
            self.at += 1
            if c == '\\':
                following = self.text[self.at:self.at + 1]
                self.at += 1
                if following != '\n':
                    word = (word or '') + following
            elif c == '$' and self.text.startswith("'", self.at):
                word = (word or '') + self.ansi()
            elif c == '$' and self.text.startswith('"', self.at):
                word = word or ''
            elif c == "'":
                word = (word or '') + self.until("'")
            elif c == '"':
                word = (word or '') + self.double(items)
            elif c in ' \t\r':
                end_word()
            elif c == '#' and word is None:
                self.at = self.text.find('\n', self.at)
                if self.at < 0:
                    self.at = len(self.text)
            elif self.text.startswith('<<<', self.at - 1):
                end_word()
                words.append('-c')
                self.at += 2
            elif self.text.startswith('<<', self.at - 1):
                end_word()
                found = re.compile(r'''<(-?)[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|\\?([^\s;&|()<>]+))''').match(self.text, self.at)
                if not found:
                    raise Unparsed('unreadable heredoc')
                self.at = found.end()
                pending.append((len(items), found))
            elif c == '\n':
                end_command()
                for first, found in pending:
                    tabs, *quoted, plain = found.groups()
                    body = self.heredoc(next(g for g in (*quoted, plain) if g is not None), tabs)
                    if any(os.path.basename(w) in SHELLS for command in items[first:] for w in command):
                        items += ['(', *Parser(body).items(), ')']
                    elif plain and not found.group(0).lstrip('<- \t').startswith('\\'):
                        Parser(body.replace('"', '') + '"').double(items)
                pending = []
            elif c in '<>' and self.text.startswith('(', self.at):
                self.at += 1
                items += ['(', *self.items(nested=True), ')']
                word = (word or '') + '$'
            elif c in '<>':
                if word and word.isdigit():
                    word = None
                end_word()
                while self.text[self.at:self.at + 1] in ('<', '>', '&', '|'):
                    self.at += 1
                target = True
            elif c == '&' and self.text.startswith('>', self.at):
                end_word()
            elif c in ';&|':
                end_command()
            elif c == '(':
                end_command()
                items.append(c)
                depth += 1
            elif c == ')':
                end_command()
                if nested and not depth:
                    return items
                items.append(c)
                depth -= 1
            else:
                word = (word or '') + c
        if nested:
            raise Unparsed('unbalanced parentheses')
        end_command()
        return items


def unwrap(words):
    if words[:1] == ['function']:
        words = words[2:]
    while words and (words[0] in KEYWORDS or re.match(r'\w+\+?=', words[0])):
        words = words[1:]
    if words and os.path.basename(words[0]) in WRAPPERS:
        for i, word in enumerate(words[1:], 1):
            if os.path.basename(word) in OPENERS:
                words = words[i:]
                break
    return [os.path.basename(words[0]), *words[1:]] if words else []


def commands(text, cwd):
    folders = [cwd]
    for item in Parser(text).items():
        if item == '(':
            folders.append(folders[-1])
        elif item == ')':
            folders = folders[:-1] or [cwd]
        else:
            words = unwrap(item)
            if words[:1] in (['cd'], ['pushd']) and len(words) > 1:
                target = words[-1]
                folders[-1] = None if '$' in target or target == '-' or folders[-1] is None else os.path.normpath(
                    os.path.join(folders[-1], os.path.expanduser(target)))
            script = None
            if words[:1] == ['eval']:
                script = ' '.join(words[1:])
            elif words and words[0] in SHELLS:
                flag = next((i for i, w in enumerate(words) if re.match(r'-\w*c$', w)), None)
                script = flag and ''.join(words[flag + 1:flag + 2])
            if script:
                yield from commands(script, folders[-1])
            elif words:
                yield folders[-1], words
