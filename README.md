# Energy Usage Analysis

Python script for analyzing half-hourly electricity data from Excel exports and producing interactive dashboards with cost comparisons.

## What it does

- Loads all `.xlsx` files from `data/`
- Converts 48 half-hour readings per day into timestamped records
- Builds one dashboard per input file
- Builds one combined dashboard across all files
- De-duplicates overlaps by timestamp (keeps the latest file in sorted order)
- Computes:
  - Consumption trends
  - Weekly payment estimates (flat vs TOU)
  - "Who won" summary (flat vs TOU)
  - Combined markdown analysis report

## Input format

Expected Excel shape per file:

- At least 51 columns
- Date in column C
- Half-hourly readings in columns D through AY (48 values per day)

## Install

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python energy_visualization.py
```

The script scans `data/*.xlsx` automatically.

## Outputs

Per-file dashboards:

- `energy_dashboard_<input_filename_without_ext>.html`

Combined outputs:

- `energy_dashboard_all_data.html`
- `energy_analysis_all_data.md`

## Pricing model

- Flat rate: `$0.166 / kWh`
- TOU rates: Dominion schedule (weekday vs weekend/holiday, summer vs winter)
- Holidays: US federal holidays (via `USFederalHolidayCalendar`)

## Notes on merged analysis

- Files often overlap in date ranges
- The combined dataset removes duplicate timestamps
- If duplicate timestamps have different values, they are treated as conflicts (reported in analysis)
- Current behavior keeps the latest file's value for overlapping timestamps

## Repo data policy

This repository is configured to avoid committing private/local data and generated artifacts:

- `data/` is ignored
- generated dashboards and analysis outputs are ignored
- local virtual env and cache files are ignored
