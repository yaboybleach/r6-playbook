"""Tests never touch the real data folder (%LOCALAPPDATA%\R6 Playbook): every default path
points into a throwaway folder, set before r6playbook is imported."""
import os
import tempfile

os.environ["R6PLAYBOOK_DATA"] = tempfile.mkdtemp(prefix="r6playbook-test-")
