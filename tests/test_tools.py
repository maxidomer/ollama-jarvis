import tempfile
import unittest
import zipfile
from pathlib import Path

from jarvis.tools import TOOLS, execute_tool


class ToolSandboxTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def call(self, name, args, approve=None):
        return execute_tool(name, args, self.root, approve=approve)

    def test_tool_catalog_has_workspace_and_system_tools(self):
        names = {item["function"]["name"] for item in TOOLS}
        expected = {
            "get_largest_files", "get_workspace_stats", "get_file_info", "get_recent_files",
            "find_files", "directory_tree", "read_file_range", "append_file",
            "calculate_file_hash", "find_duplicate_files", "copy_file", "move_file",
            "create_zip", "extract_zip", "get_system_info", "get_running_processes",
        }
        self.assertTrue(expected.issubset(names))

    def test_write_and_read(self):
        result = self.call("write_file", {"path": "notes/test.txt", "content": "hello"})
        self.assertIn("сохран", result.lower())
        self.assertEqual(self.call("read_file", {"path": "notes/test.txt"}), "hello")

    def test_path_traversal_is_rejected(self):
        result = self.call("read_file", {"path": "../outside.txt"})
        self.assertIn("пределы", result.lower())

    def test_overwrite_requires_approval(self):
        self.call("write_file", {"path": "a.txt", "content": "first"})
        result = self.call("write_file", {"path": "a.txt", "content": "second"})
        self.assertIn("отменено", result.lower())
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "first")

    def test_delete_requires_approval(self):
        (self.root / "a.txt").write_text("x", encoding="utf-8")
        result = self.call("delete_file", {"path": "a.txt"})
        self.assertIn("отменено", result.lower())
        self.assertTrue((self.root / "a.txt").exists())

    def test_ask_user_returns_user_answer(self):
        result = execute_tool("ask_user", {"question": "Which option?", "options": ["A", "B"]},
                              self.root, ask=lambda question, options: f"{question} -> {options[1]}")
        self.assertEqual(result, "Which option? -> B")

    def test_dangerous_powershell_pattern_is_blocked(self):
        result = self.call("run_powershell", {"command": "Format-Volume -DriveLetter C"}, approve=lambda *_: True)
        self.assertIn("заблокирована", result.lower())

    def test_largest_files_sorted_by_size(self):
        (self.root / "small.txt").write_bytes(b"1")
        (self.root / "large.bin").write_bytes(b"123456789")
        result = self.call("get_largest_files", {"path": ".", "count": 2})
        self.assertLess(result.index("large.bin"), result.index("small.txt"))
        self.assertIn("9 bytes", result)

    def test_workspace_stats(self):
        (self.root / "a.txt").write_bytes(b"123")
        (self.root / "folder").mkdir()
        (self.root / "folder" / "b.txt").write_bytes(b"12345")
        result = self.call("get_workspace_stats", {"path": "."})
        self.assertIn('"files": 2', result)
        self.assertIn('"total_bytes": 8', result)

    def test_find_files(self):
        (self.root / "one.py").write_text("x", encoding="utf-8")
        (self.root / "two.txt").write_text("y", encoding="utf-8")
        result = self.call("find_files", {"path": ".", "pattern": "*.py", "recursive": True})
        self.assertIn("one.py", result)
        self.assertNotIn("two.txt", result)

    def test_append_requires_approval_for_existing_file(self):
        target = self.root / "note.txt"
        target.write_text("before", encoding="utf-8")
        denied = self.call("append_file", {"path": "note.txt", "content": " after"})
        self.assertIn("отменено", denied.lower())
        self.assertEqual(target.read_text(encoding="utf-8"), "before")
        allowed = self.call("append_file", {"path": "note.txt", "content": " after"}, approve=lambda *_: True)
        self.assertIn("добавлен", allowed.lower())
        self.assertEqual(target.read_text(encoding="utf-8"), "before after")

    def test_copy_and_move_require_approval_when_overwriting_or_moving(self):
        (self.root / "source.txt").write_text("data", encoding="utf-8")
        denied = self.call("move_file", {"source": "source.txt", "destination": "renamed.txt"})
        self.assertIn("отменено", denied.lower())
        self.assertTrue((self.root / "source.txt").exists())
        allowed = self.call("move_file", {"source": "source.txt", "destination": "renamed.txt"},
                            approve=lambda *_: True)
        self.assertIn("перемещён", allowed.lower())
        self.assertTrue((self.root / "renamed.txt").exists())

    def test_hash_and_duplicate_detection(self):
        (self.root / "a.bin").write_bytes(b"same bytes")
        (self.root / "b.bin").write_bytes(b"same bytes")
        result = self.call("find_duplicate_files", {"path": "."})
        self.assertIn("a.bin", result)
        self.assertIn("b.bin", result)
        self.assertIn("SHA-256", self.call("calculate_file_hash", {"path": "a.bin"}))

    def test_zip_create_and_extract(self):
        source = self.root / "source"
        source.mkdir()
        (source / "hello.txt").write_text("hello", encoding="utf-8")
        created = self.call("create_zip", {"source": "source", "destination": "backup.zip"})
        self.assertIn("Создан архив", created)
        extracted = self.call("extract_zip", {"source": "backup.zip", "destination": "restored"},
                              approve=lambda *_: True)
        self.assertIn("распакован", extracted.lower())
        self.assertEqual((self.root / "restored" / "hello.txt").read_text(encoding="utf-8"), "hello")

    def test_zip_path_traversal_is_rejected(self):
        archive = self.root / "unsafe.zip"
        with zipfile.ZipFile(archive, "w") as stream:
            stream.writestr("../outside.txt", "nope")
        result = self.call("extract_zip", {"source": "unsafe.zip", "destination": "out"},
                           approve=lambda *_: True)
        self.assertIn("небезопасный путь", result.lower())
        self.assertFalse((self.root.parent / "outside.txt").exists())

    def test_system_info_is_available(self):
        result = self.call("get_system_info", {})
        self.assertIn("python", result.lower())
        self.assertIn("workspace_drive_free", result)

    def test_file_info_and_tree(self):
        (self.root / "folder").mkdir()
        (self.root / "folder" / "x.txt").write_text("ok", encoding="utf-8")
        self.assertIn('"type": "file"', self.call("get_file_info", {"path": "folder/x.txt"}))
        self.assertIn("x.txt", self.call("directory_tree", {"path": ".", "max_depth": 3}))


if __name__ == "__main__":
    unittest.main()
