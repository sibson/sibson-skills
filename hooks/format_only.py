#!/usr/bin/env python3
import ast
import difflib
import inspect
import io
import os
import re
import sys
import tokenize

LAYOUT = (tokenize.ENCODING, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER)
PUNCTUATION = ('(', ')', ',', ';')
FSTRING_START = getattr(tokenize, 'FSTRING_START', -1)
FSTRING_END = getattr(tokenize, 'FSTRING_END', -1)
DOCUMENTED = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
ENTRY = re.compile(r'\s*(["\'])[^"\']*\1,?\s*')


def syntax(source):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, DOCUMENTED) and ast.get_docstring(node, clean=False) is not None:
            doc = node.body[0].value
            doc.value = '\n'.join(line.rstrip() for line in inspect.cleandoc(doc.value).split('\n')).strip()
    return ast.dump(tree)


def comments(source):
    found, anchor, depth, previous = [], 0, 0, None
    for token in tokenize.tokenize(io.BytesIO(source).readline):
        if token.type == tokenize.COMMENT:
            own_line = not token.line[:token.start[1]].strip()
            found.append((anchor, own_line, token.string[1:].strip()))
        elif token.type not in LAYOUT:
            joined = token.type in (tokenize.STRING, FSTRING_START) and previous in (tokenize.STRING, FSTRING_END)
            anchor += not (depth or joined or token.string in PUNCTUATION)
            depth += (token.type == FSTRING_START) - (token.type == FSTRING_END)
            previous = token.type
    return found


def same_python(old, new):
    try:
        return syntax(old) == syntax(new) and comments(old) == comments(new)
    except (SyntaxError, ValueError, tokenize.TokenError):
        return False


def fewer_exclusions(old, new):
    try:
        import tomllib
        before, after = old.decode(), new.decode()
        configs = tomllib.loads(before), tomllib.loads(after)
    except (ImportError, ValueError):
        return False
    lines = before.splitlines()
    for tag, first, last, _, _ in difflib.SequenceMatcher(None, lines, after.splitlines(), autojunk=False).get_opcodes():
        if tag != 'equal' and (tag != 'delete' or not all(ENTRY.fullmatch(line) for line in lines[first:last])):
            return False
    listed, kept = (c.get('tool', {}).get('ruff', {}).get('format', {}).pop('exclude', []) for c in configs)
    return configs[0] == configs[1] and set(kept) <= set(listed)


def format_only(path, old, new):
    if path.endswith(('.py', '.pyi')):
        return same_python(old, new)
    return os.path.basename(path) == 'pyproject.toml' and fewer_exclusions(old, new)


if __name__ == '__main__':
    path, old, new = sys.argv[1:]
    with open(old, 'rb') as before, open(new, 'rb') as after:
        sys.exit(not format_only(path, before.read(), after.read()))
