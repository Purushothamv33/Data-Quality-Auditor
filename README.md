
# CSV Data Quality Auditor

A command-line tool that finds common data-quality problems in a CSV file before the data is analysed or imported into a database.

## Project Overview

Bad input leads to bad analysis. This tool reads a CSV file, checks it, prints a readable summary, saves a detailed JSON report and exports a copy without duplicate rows. The input file is never modified.

## Features

- Row and column counts, plus overall completeness percentage
- Missing values per column (blank, `NA`, `N/A`, `NULL`; case-insensitive)
- Duplicate record detection (all columns equal after trimming spaces; case-sensitive)
- Email syntax validation
- Strict `YYYY-MM-DD` date validation, including leap years
- Line numbers for every duplicate and invalid value
- JSON quality report and de-duplicated CSV export
- Clear errors for bad paths, empty files, wrong field counts, unclosed quotes, blank or repeated headers and non-UTF-8 files
- Existing output files are protected unless `--force` is given

## Technologies Used

Python 3.9+ standard library only: `argparse`, `csv`, `json`, `re`, `dataclasses`, `datetime`, `pathlib`, `unittest`.

## Installation

```bash
git clone https://github.com/Purushothamv33/Portfolio.git
cd Portfolio/daily-projects/03-csv-data-quality-auditor
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt  # installs nothing: no third-party packages
```

If you downloaded the ZIP, extract it and `cd 03-csv-data-quality-auditor` instead of cloning. On macOS or Linux, use `python3` if `python` is unavailable.

## How to Run

```bash
python data_auditor.py sample_customers.csv
```

Outputs are written to `output/`:

- `sample_customers_report.json`
- `sample_customers_cleaned.csv`

## Example Commands

```bash
# Run again, replacing earlier outputs
python data_auditor.py sample_customers.csv --force

# Choose output locations
python data_auditor.py sample_customers.csv --report reports/q.json --cleaned reports/clean.csv

# Name the columns to validate
python data_auditor.py sample_customers.csv --email-columns email --date-columns signup_date date_of_birth --force

# Semicolon-separated file (use your own file name)
python data_auditor.py your_file.csv --delimiter ";"

# Help and tests
python data_auditor.py --help
python -m unittest -v
```

By default, columns whose names contain the word `email`/`mail` or `date`/`dob` (for example `signup_date`) are validated. For other names, such as `joined`, use the column options.

The exit code is `0` when the audit completes (even if problems are found) and `1` for file, CSV or output errors. Invalid command-line options exit with `2`.

## Sample Output

```text
========================================================
CSV DATA QUALITY SUMMARY
========================================================
File              : sample_customers.csv
Rows              : 14
Columns           : 7
Completeness      : 93.88%
Missing values    : 6
Duplicate rows    : 2
Invalid emails    : 4
Invalid dates     : 3

Missing values by column:
  customer_id      0  (0.0%)
  full_name        1  (7.14%)
  email            1  (7.14%)
  city             1  (7.14%)
  signup_date      1  (7.14%)
  date_of_birth    1  (7.14%)
  total_spend      1  (7.14%)

Duplicate rows:
  - line 8 repeats line 3
  - line 13 repeats line 2

Invalid emails:
  - line 4, email: 'rohan.mehta@example'
  - line 7, email: 'ananya.rao.example.com'
  - line 10, email: 'meera..das@example.com'
  - line 14, email: 'nikhil@@example.com'

Invalid dates:
  - line 6, signup_date: '2024-13-05'
  - line 9, signup_date: '15/05/2024'
  - line 10, date_of_birth: '1999-02-29'

JSON report : output/sample_customers_report.json
Cleaned CSV : output/sample_customers_cleaned.csv
```

Excerpt from the JSON report:

```json
{
  "summary": {
    "rows": 14,
    "columns": 7,
    "missing_values": 6,
    "completeness_percent": 93.88,
    "duplicate_rows": 2,
    "rows_after_deduplication": 12,
    "invalid_emails": 4,
    "invalid_dates": 3
  },
  "duplicates": [
    {"line": 8, "duplicate_of_line": 3},
    {"line": 13, "duplicate_of_line": 2}
  ]
}
```

All names and addresses in `sample_customers.csv` are fictional and use reserved `example` domains.

## Folder Structure

```text
03-csv-data-quality-auditor/
├── data_auditor.py        # Application source
├── sample_customers.csv   # Fictional data with intentional issues
├── test_data_auditor.py   # Unit tests
├── requirements.txt       # Dependencies (none)
└── README.md              # Documentation
```

## Limitations

- "Cleaned" means duplicate rows (and blank lines) are removed. Missing and invalid values are reported, not changed.
- Email checks cover common ASCII syntax only; they do not confirm that a mailbox exists.
- The whole file is loaded into memory.
- Issue counts include repeated rows, because the audit describes the original file.

## Practical Real-World Applications

- Checking CRM or customer exports before a database import
- Pre-analysis checks for data science and Power BI datasets
- Validating sign-up or event registration lists before a mailing
- A quality gate for files received from vendors or other teams

## Future Improvements

- Configurable rules (required columns, ranges, unique keys) from a config file
- Fuzzy duplicate detection
- Streaming for very large files
- HTML report with charts
- Fail the run when quality thresholds are not met, for CI pipelines
