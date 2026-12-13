# npidata (Python SDK)

Official zero-dependency Python SDK and CLI for the **[NPIData.net](https://npidata.net/api-docs/)** REST API — combining **CMS NPPES v2.1**, **HHS OIG LEIE Exclusions**, **Medicare PECOS Order & Referring Eligibility**, **Medicare Part B Utilization**, and **NUCC-to-CMS Specialty Crosswalks** in a single JSON call.

- **API Documentation:** [https://npidata.net/api-docs/](https://npidata.net/api-docs/)
- **Free Bulk 25-NPI + OIG CSV Checker:** [https://npidata.net/tools/bulk-npi-checker/](https://npidata.net/tools/bulk-npi-checker/)
- **HHS OIG LEIE Exclusion Search:** [https://npidata.net/tools/oig-exclusion-search/](https://npidata.net/tools/oig-exclusion-search/)
- **Medical Billing & Compliance Guides:** [https://npidata.net/clinical-guides/](https://npidata.net/clinical-guides/)

## Features

- **Zero external runtime dependencies** (uses Python standard library `urllib.request`, `json`, and `concurrent.futures`)
- **Full provider enrichment** via `GET /api/v1/npi/{npi}` (`get_provider`)
- **HHS OIG LEIE screening** supporting standard and privacy-redacted profiles (`is_oig_excluded`)
- **3-state CMS PECOS eligibility helper** (`get_pecos_eligibility`) handling enrolled individuals (`PARTB`), unlisted/NPI-2 records (`{"note": ...}` -> `None`), and privacy-redacted records (`None`)
- **Concurrency-bounded batch lookup** (`batch_lookup`, max 4 workers, automatic deduplication, per-NPI error isolation)
- **Built-in CLI** (`npidata 1003000126`)

## Installation

```bash
pip install npidata
```

Or install directly from source:

```bash
pip install .
```

Requires Python 3.9+.

## Quick Start

```python
from npidata import (
    NpiDataClient,
    NpiNotFoundError,
    batch_lookup,
    get_pecos_eligibility,
    get_provider,
    is_oig_excluded,
)

# 1. Single provider lookup
provider = get_provider("1003000126")
print(provider["basic"]["first_name"], provider["basic"]["last_name"])
print(provider["enrichment"]["cms_medicare_crosswalk"])

# 2. Check HHS OIG LEIE exclusion status
print("Excluded?", is_oig_excluded("1003005315"))  # True

# 3. Check Medicare PECOS Order & Referring eligibility
pecos = get_pecos_eligibility("1003000126")
if pecos is not None:
    print("PECOS Part B:", pecos["PARTB"], "DME:", pecos["DME"])
else:
    print("Not listed in CMS Order & Referring PECOS file or redacted")

# 4. Concurrent batch screening (deduplicated, bounded to <= 4 workers)
results = batch_lookup(["1003000126", "1003005315", "0000000000"])
for item in results:
    if item["ok"]:
        excluded = item["data"]["compliance"]["oig_leie_exclusion"]["excluded"]
        print(item["npi"], "excluded=" + str(excluded))
    else:
        print(item["npi"], "error=" + item["error"])
```

## Client Configuration & Error Handling

```python
from npidata import NpiApiError, NpiDataClient, NpiNotFoundError

client = NpiDataClient(
    base_url="https://npidata.net",
    timeout=10.0,
    user_agent="my-credentialing-pipeline/1.0",
)

try:
    profile = client.get_provider("1003000126")
except ValueError as exc:
    # Invalid 10-digit NPI format
    print("Invalid NPI:", exc)
except NpiNotFoundError as exc:
    # HTTP 404 from API
    print("Not found:", exc.npi)
except NpiApiError as exc:
    # Network timeout or non-404 HTTP error
    print("API error:", exc.status_code, exc)
```

## CLI Usage

```bash
# Full JSON profile
npidata 1003000126

# OIG exclusion flag only
npidata --oig-only 1003005315

# PECOS Order & Referring eligibility flags only
npidata --pecos-only 1003000126

# Batch lookup multiple NPIs
npidata 1003000126 1003005315
```

## PECOS 3-State Contract (`get_pecos_eligibility`)

| Live API State | `cms_pecos_eligibility` Shape | `get_pecos_eligibility(npi)` Return |
|---|---|---|
| Enrolled individual provider (e.g. `1003000126`) | `{"NPI": "...", "PARTB": "Y", "DME": "Y", ...}` | `dict` with PECOS flags |
| Unlisted or institutional NPI-2 (e.g. `1003005315`) | `{"note": "Not listed in CMS Order & Referring PECOS file or institutional NPI-2"}` | `None` |
| Privacy-redacted profile | `status == "contact_redacted_by_provider"`, `compliance` omitted | `None` |

If you need the raw explanatory note for unlisted providers, inspect `get_provider(npi)["compliance"]["cms_pecos_eligibility"]`.

## Related Tools & Resources

- Interactive Web API Docs: [https://npidata.net/api-docs/](https://npidata.net/api-docs/)
- Browser-Based Bulk 25-NPI & OIG CSV Tool: [https://npidata.net/tools/bulk-npi-checker/](https://npidata.net/tools/bulk-npi-checker/)
- HHS OIG LEIE Sanction Search: [https://npidata.net/tools/oig-exclusion-search/](https://npidata.net/tools/oig-exclusion-search/)
- CMS-1500, PECOS & OIG Compliance Guides: [https://npidata.net/clinical-guides/](https://npidata.net/clinical-guides/)

## License

MIT License — see [LICENSE](./LICENSE).
