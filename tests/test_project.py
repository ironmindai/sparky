"""Checks on the repository itself: defaults parse, the docs are in step, and nothing personal slipped in."""
import ast
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


class Defaults(unittest.TestCase):
    def test_defaults_are_a_literal_dict_and_every_restart_key_exists(self):
        tree = ast.parse(read('sparky', 'daemon.py'))
        defaults = restart = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                if node.targets[0].id == 'DEFAULTS':
                    defaults = {k.value: ast.literal_eval(v) for k, v in zip(node.value.keys, node.value.values)}
                if node.targets[0].id == 'RESTART_KEYS':
                    restart = set(ast.literal_eval(node.value))
        self.assertTrue(defaults)
        self.assertTrue(restart <= set(defaults), restart - set(defaults))

    def test_generated_config_docs_are_current(self):
        before = (read('config.example.toml'), read('docs', 'configuration.md'))
        subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'gen-config-docs.py')], check=True,
                       capture_output=True)
        after = (read('config.example.toml'), read('docs', 'configuration.md'))
        self.assertEqual(before, after, 'run tools/gen-config-docs.py and commit the result')


class NothingPersonal(unittest.TestCase):
    """A public repository: no secrets, no private hosts, no one's name or machine."""
    PATTERNS = [r'/home/[a-z]+/', r'ubuntu-yoga', r'xi-api-key\s*[:=]\s*["\'][A-Za-z0-9]', r'sk-[A-Za-z0-9]{20,}',
                r'-----BEGIN [A-Z ]*PRIVATE KEY', r'ssh dev\b', r'@gmail\.com']

    def test_no_personal_strings(self):
        bad = []
        for base, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in ('.git', '.venv', '.venv-kbd', '__pycache__', 'node_modules', 'playground')]
            for name in files:
                if name.endswith(('.raw', '.onnx', '.npy', '.npz', '.pyc', '.png')) or name == 'test_project.py':
                    continue
                path = os.path.join(base, name)
                try:
                    text = open(path, encoding='utf-8').read()
                except (UnicodeDecodeError, OSError):
                    continue
                for pattern in self.PATTERNS:
                    for m in re.finditer(pattern, text):
                        bad.append(f'{os.path.relpath(path, ROOT)}: {m.group(0)}')
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
