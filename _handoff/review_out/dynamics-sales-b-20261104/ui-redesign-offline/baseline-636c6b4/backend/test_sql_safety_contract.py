"""Isolated lexical contracts. Run with -I -S -B; no application startup."""
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / '.venv/Lib/site-packages')]
from app.sql.safety import UnsafeSqlError, validate_select


class SafetyContract(unittest.TestCase):
    def test_valid_literals_and_identifiers(self):
        for sql in ["SELECT 1", "SELECT '-- /* */'", "SELECT N'a''--b'",
                    "SELECT [a--b] FROM [x/*y*/]", 'SELECT "a--b"', "SELECT 'delete; x'"]:
            with self.subTest(sql=sql):
                self.assertEqual(validate_select(sql), sql)

    def test_comments_and_malformed(self):
        for sql in ["SELECT 1 --", "-- x\nSELECT 1", "SELECT /* */ 1", "SELECT 1/**/",
                    "/*x*/", "SELECT 'unterminated", "SELECT [unterminated", "", "   ",
                    "SELECT 1; DELETE FROM x", "SELECT [a--b]; DELETE FROM x"]:
            with self.subTest(sql=sql), self.assertRaises(UnsafeSqlError):
                validate_select(sql)


if __name__ == '__main__':
    unittest.main()
