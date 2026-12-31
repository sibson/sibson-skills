import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pr_gate import format_only, ruff_fetched  # noqa: E402

BEFORE = """import os
def load( names,retries=3 ):
    '''Load each name.
        Later names win.
    '''
    #retry covers a slow mount
    found={}
    for name in names: found[name]=os.path.join('/srv', name, 'config', 'settings', 'overrides.json')  # noqa: E501
    message = (f"loaded {len(found)} "
               f"of {len(names)}")
    return found,message
"""

AFTER = '''import os


def load(names, retries=3):
    """Load each name.
    Later names win.
    """
    # retry covers a slow mount
    found = {}
    for name in names:
        found[name] = os.path.join("/srv", name, "config", "settings", "overrides.json")  # noqa: E501
    message = f"loaded {len(found)} of {len(names)}"
    return found, message
'''

PYPROJECT = """[tool.ruff]
line-length = 100

[tool.ruff.format]
exclude = [
    "a.py",
    "b.py",
]
"""


def passes(old, new, path='load.py', config=''):
    with tempfile.TemporaryDirectory() as top:
        with open(os.path.join(top, 'pyproject.toml'), 'w') as f:
            f.write(config)
        return format_only(top, path, old.encode(), new.encode())


class TestPython(unittest.TestCase):
    def test_what_ruff_format_does_passes(self):
        self.assertTrue(passes(BEFORE, AFTER))

    def test_a_hand_layout_edit_is_gated(self):
        self.assertFalse(passes(AFTER, AFTER.replace('"/srv"', "'/srv'")))

    def test_undoing_the_format_is_gated(self):
        self.assertFalse(passes(AFTER, BEFORE))

    def test_an_edit_on_top_of_the_format_is_gated(self):
        self.assertFalse(passes(BEFORE, AFTER + '\n'))

    def test_changed_code_is_gated(self):
        self.assertFalse(passes(BEFORE, AFTER.replace('retries=3', 'retries=4')))

    def test_a_reworded_comment_is_gated(self):
        self.assertFalse(passes(BEFORE, AFTER.replace('slow mount', 'slow disk')))

    def test_a_removed_comment_is_gated(self):
        self.assertFalse(passes(BEFORE, AFTER.replace('    # retry covers a slow mount\n', '')))

    def test_a_reworded_docstring_is_gated(self):
        self.assertFalse(passes(BEFORE, AFTER.replace('Later names win', 'Later names lose')))

    def test_indentation_inside_a_docstring_is_gated(self):
        self.assertFalse(passes('def f():\n    """A.\n\n    B:\n        c\n    """\n', 'def f():\n    """A.\n\n    B:\n    c\n    """\n'))

    def test_a_pragma_moved_to_another_line_is_gated(self):
        self.assertFalse(passes('a = f()  # noqa\nb = g()\n', 'a = f()\nb = g()  # noqa\n'))

    def test_a_trailing_comment_moved_to_its_own_line_is_gated(self):
        self.assertFalse(passes('a = 1  # why\nb = 2\n', 'a = 1\n# why\nb = 2\n'))

    def test_a_comment_moved_between_strings_is_gated(self):
        self.assertFalse(passes('a = [\n    "x",  # why\n    "y",\n]\n', 'a = [\n    "x",\n    "y",  # why\n]\n'))

    def test_a_file_that_does_not_parse_is_gated(self):
        self.assertFalse(passes('print "a"\n', 'print "a"\n\n'))

    def test_the_projects_ruff_settings_apply(self):
        old, new = "a = ['one', 'two']\n", "a = [\n    'one',\n    'two',\n]\n"
        self.assertFalse(passes(old, new))
        self.assertTrue(passes(old, new, config="[tool.ruff]\nline-length = 15\nformat.quote-style = 'single'\n"))

    def test_a_file_excluded_from_formatting_is_gated(self):
        self.assertFalse(passes(BEFORE, AFTER, config="[tool.ruff]\nforce-exclude = true\nformat.exclude = ['load.py']\n"))

    def test_without_uvx_a_reformatted_file_is_gated(self):
        ruff_fetched.cache_clear()
        self.addCleanup(ruff_fetched.cache_clear)
        with mock.patch.dict(os.environ, PATH=''):
            self.assertFalse(passes(BEFORE, AFTER))

    def test_other_languages_are_gated(self):
        self.assertFalse(passes('a = 1;\n', 'a = 1;\n\n', 'app.js'))


class TestExcludeList(unittest.TestCase):
    def passes(self, new):
        return passes(PYPROJECT, new, 'pyproject.toml')

    def test_a_file_taken_off_it_passes(self):
        self.assertTrue(self.passes(PYPROJECT.replace('    "a.py",\n', '')))

    def test_a_file_added_to_it_is_gated(self):
        self.assertFalse(self.passes(PYPROJECT.replace('    "a.py",\n', '    "a.py",\n    "c.py",\n')))

    def test_a_comment_removed_with_an_entry_is_gated(self):
        old = PYPROJECT.replace('    "b.py",\n', '    # keep\n    "b.py",\n')
        self.assertFalse(passes(old, old.replace('    "a.py",\n    # keep\n', ''), 'pyproject.toml'))

    def test_a_comment_removed_beside_two_entries_on_a_line_is_gated(self):
        old = PYPROJECT.replace('    "a.py",\n    "b.py",\n', '    # keep\n    "a.py", "b.py",\n')
        self.assertFalse(passes(old, old.replace('    # keep\n    "a.py", "b.py",\n', ''), 'pyproject.toml'))

    def test_changed_line_endings_are_gated(self):
        self.assertFalse(self.passes(PYPROJECT.replace('\n', '\r\n')))

    def test_another_setting_is_gated(self):
        self.assertFalse(self.passes(PYPROJECT.replace('100', '120')))

    def test_an_entry_removed_from_another_list_is_gated(self):
        old = PYPROJECT + '[tool.other]\nskip = [\n    "a.py",\n]\n'
        self.assertFalse(passes(old, old.replace('skip = [\n    "a.py",\n', 'skip = [\n'), 'pyproject.toml'))


if __name__ == '__main__':
    unittest.main()
