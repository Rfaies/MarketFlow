# Generated data

This folder contains CSV files created by the Phase 1 synthetic data generator.
`generated/products.csv` describes the fictional stationery catalog and starting
stock. `generated/sales.csv` contains dated sample transactions for roughly the
previous six months. All records are synthetic demo data; they do not represent
real people, businesses, or transactions.

Run `python -m utils.data_generator` from the project root to create the files.
The generator will not replace existing CSV files unless its `save_data` function
is explicitly called with `overwrite=True`.
