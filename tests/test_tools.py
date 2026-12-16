import tempfile
import unittest
from pathlib import Path

from jarvis.tools import execute_tool


class ToolSandboxTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_write_and_read(self):
        result = execute_tool("write_file", {"path": "notes/test.txt", "content": "hello"}, self.root)
        self.assertIn("сохран", result.lower())
        self.assertEqual(execute_tool("read_file", {"path": "notes/test.txt"}, self.root), "hello")

    def test_path_traversal_is_rejected(self):
        result = execute_tool("read_file", {"path": "../outside.txt"}, self.root)
        self.assertIn("пределы", result.lower())

    def test_overwrite_requires_approval(self):
        execute_tool("write_file", {"path": "a.txt", "content": "first"}, self.root)
        result = execute_tool("write_file", {"path": "a.txt", "content": "second"}, self.root)
        self.assertIn("отменено", result.lower())
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "first")

    def test_delete_requires_approval(self):
        (self.root / "a.txt").write_text("x", encoding="utf-8")
        result = execute_tool("delete_file", {"path": "a.txt"}, self.root)
        self.assertIn("отменено", result.lower())
        self.assertTrue((self.root / "a.txt").exists())

    def test_ask_user_returns_user_answer(self):
        result = execute_tool(
            "ask_user",
            {"question": "Which option?", "options": ["A", "B"]},
            self.root,
            ask=lambda question, options: f"{question} -> {options[1]}",
        )
        self.assertEqual(result, "Which option? -> B")

    def test_dangerous_powershell_pattern_is_blocked(self):
        result = execute_tool("run_powershell", {"command": "Format-Volume -DriveLetter C"}, self.root, lambda *_: True)
        self.assertIn("заблокирована", result.lower())


if __name__ == "__main__":
    unittest.main()
