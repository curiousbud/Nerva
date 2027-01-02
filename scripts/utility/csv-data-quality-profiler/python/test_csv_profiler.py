"""Unit tests for the CSV profiler."""
import io
import unittest
from csv_profiler import CSVProfileError, classify, profile_csv


class NonSeekable(io.StringIO):
    def seek(self, *args):
        raise OSError("not seekable")


class CSVProfilerTests(unittest.TestCase):
    def test_type_inference(self):
        self.assertEqual([classify(x) for x in ("-2", "1.5", "YES", "2024-01-01", "2024-01-01T10:30:00", "hello")],
                         ["integer", "decimal", "boolean", "date", "datetime", "text"])

    def test_numeric_and_missing_statistics(self):
        report = profile_csv(io.StringIO("name,age\nAda,10\nGrace,20\nLinus,NA\n"))
        age = report["columns"][1]
        self.assertEqual((report["rows"], report["columns_count"]), (3, 2))
        self.assertEqual((age["data_type"], age["missing"], age["min"], age["max"], age["mean"]),
                         ("integer", 1, "10", "20", "15"))

    def test_delimiter_duplicates_and_malformed_rows(self):
        report = profile_csv(io.StringIO("name;score\nAda;10\nAda;10\nBob;12;extra\n"))
        self.assertEqual(report["delimiter"], ";")
        self.assertEqual(report["duplicate_rows"], 1)
        self.assertEqual((report["rows_with_extra_fields"], report["extra_fields"]), (1, 1))

    def test_non_seekable_stream(self):
        data = "name;value\n" + "".join(f"item-{i};{i}\n" for i in range(1000))
        report = profile_csv(NonSeekable(data))
        self.assertEqual((report["delimiter"], report["rows"]), (";", 1000))

    def test_bom_custom_null_and_short_rows(self):
        report = profile_csv(io.StringIO("\ufeffid,name,value\n1,Ada,UNKNOWN\n2\n"), null_values={"", "unknown"})
        self.assertEqual(report["columns"][0]["name"], "id")
        self.assertEqual(report["columns"][2]["missing"], 2)
        self.assertEqual(report["rows_with_missing_fields"], 1)

    def test_duplicate_headers_and_empty_file_rejected(self):
        for source in ("", "id,ID\n1,2\n", ",value\n1,2\n"):
            with self.subTest(source=source), self.assertRaises(CSVProfileError):
                profile_csv(io.StringIO(source))

    def test_invalid_delimiter_rejected(self):
        with self.assertRaises(CSVProfileError):
            profile_csv(io.StringIO("a,b\n1,2\n"), delimiter="||")

    def test_duplicate_check_can_be_disabled(self):
        report = profile_csv(io.StringIO("id\n1\n1\n"), check_duplicates=False)
        self.assertIsNone(report["duplicate_rows"])


if __name__ == "__main__":
    unittest.main()
