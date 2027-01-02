# CSV Data Quality Profiler

Inspect a CSV file and produce a quick, reproducible profile of its structure and data quality. The Python implementation uses only the standard library and reads file rows sequentially.

**Difficulty:** Beginner

## ✨ Features

- Detects comma, semicolon, tab, and pipe delimiters, or accepts an explicit delimiter
- Reports row and column counts, missing values, distinct values, and representative samples
- Infers common column types: boolean, integer, decimal, date, datetime, text, or empty
- Calculates minimum, maximum, and mean for numeric columns
- Detects exact duplicate rows and reports rows with missing or extra fields
- Writes a readable terminal report or machine-readable JSON
- Supports UTF-8 with BOM, custom encodings, standard input, and custom null markers
- Uses no third-party dependencies

## 📋 Requirements

- Python 3.9+
- Python standard library only

## 🚀 Usage

Run the profiler from the repository root:

```bash
python scripts/utility/csv-data-quality-profiler/python/csv_profiler.py data.csv
```

Output JSON for downstream processing:

```bash
python scripts/utility/csv-data-quality-profiler/python/csv_profiler.py data.csv --format json
```

Choose a delimiter and save the report:

```bash
python scripts/utility/csv-data-quality-profiler/python/csv_profiler.py data.csv --delimiter ";" --format json --output profile.json
```

Read from standard input and add a project-specific null marker:

```bash
cat data.csv | python scripts/utility/csv-data-quality-profiler/python/csv_profiler.py - --null-value "not provided"
```

Skip exact duplicate detection for a large file when reducing memory use is more important than duplicate counts:

```bash
python scripts/utility/csv-data-quality-profiler/python/csv_profiler.py large.csv --skip-duplicate-check
```

## 🧪 Tests

Run the unit tests with the standard library:

```bash
python -m unittest discover -s scripts/utility/csv-data-quality-profiler/python -p "test_*.py" -v
```

## 📊 Notes on the report

- The default missing-value markers are blank strings, `NA`, `N/A`, `NULL`, `NONE`, and `NAN` (case-insensitive). Add more with `--null-value`.
- Type inference is intentionally conservative and is based on non-missing values. Mixed or unrecognized values are reported as `text`.
- Duplicate detection is exact: whitespace and value differences are preserved. It keeps row fingerprints in memory; use `--skip-duplicate-check` to disable this check.
- Short rows are padded with missing values for profiling. Extra fields are counted but are not assigned to a column because the header has no corresponding name.
- The profiler does not modify the input file or attempt to repair data.
