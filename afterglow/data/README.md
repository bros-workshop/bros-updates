# Afterglow data

`places.tsv` is the offline city list behind `bro afterglow at sunset in <city>`. Columns, tab separated: name,
country, admin1 (state or province name, may be empty), latitude, longitude (two decimals).

- Source: GeoNames `cities15000.zip` with `admin1CodesASCII.txt` and `countryInfo.txt` from
  https://download.geonames.org/export/dump/, downloaded 2026-12-13.
- License: Creative Commons Attribution 4.0 (https://creativecommons.org/licenses/by/4.0/). Data from
  GeoNames, https://www.geonames.org. The cut keeps every national capital plus every city of at least 350,000
  people, so it is a selection and has been reduced and reformatted from the original.
- Rebuild: `python3 -I afterglow/tools/gen-places.py DOWNLOAD_DIR` (the generator reads the downloaded files and
  runs nothing from them).
