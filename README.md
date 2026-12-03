# DTO TUI

A terminal UI that totals **AWS data transfer volume** (GB) for a week, a month or a custom date range. By default it shows traffic to and from the internet: egress leaving AWS and ingress arriving in AWS. A switch adds traffic that stays on AWS's network (inter-AZ, inter-region and to CloudFront). It breaks the volume down by region, account, direction, transfer type, service, usage type, cost allocation tag (for example a VPC tag) or cost category. It reports volume only, not cost.

It's a single self-contained Python script ([`dto_tui.py`](dto_tui.py)) built on [Textual](https://textual.textualize.io/) and boto3, with AWS Cost Explorer as the data source, or [CSV files exported with the AWS CLI](docs/csv-data.md). It's a terminal port of the [DTO Explorer](https://github.com/zscclabs/dto-explorer) web app with the data-accuracy changes below.

![DTO TUI: KPIs, volume sparklines, share by transfer type and a breakdown by VPC tag](docs/screenshot.png)

## Features
- **Periods:** weekly (Monday–Sunday) or monthly with previous/next navigation, or a custom range with presets (last 7/30/90 days, year to date, last 12 months)
- **Headline numbers:** internet egress and ingress volume (plus transit inside AWS when shown), each with the change against the previous period, plus the top contributor
- **Charts and table:** egress and ingress sparklines, share by transfer type, and a sortable, searchable table with drill-down
- **Filters:** account, region, direction and transfer type, plus drill-down filters on any dimension
- **Other:** [CSV files as a data source](docs/csv-data.md), CSV export, [Include traffic within AWS](#internet-traffic-by-default) and [Include NAT volume](#avoiding-double-counting) switches, and a mock-data mode that needs no AWS account

## Quick start
You need [uv](https://docs.astral.sh/uv/). The script declares its dependencies inline ([PEP 723](https://peps.python.org/pep-0723/)), so uv installs them on first run, and you can copy the file anywhere. Download it from the [latest release](https://github.com/zscclabs/dto/releases/latest), or a specific version from [Releases](https://github.com/zscclabs/dto/releases).

```bash
curl -LO https://github.com/zscclabs/dto/releases/latest/download/dto_tui.py

uv run dto_tui.py --mock --tag-key vpc          # synthetic data, no AWS needed

aws sso login --profile my-profile               # or any other way of getting credentials
uv run dto_tui.py --profile my-profile           # real data
```

### CSV files instead of Cost Explorer
Export the data once with the AWS CLI, then run the TUI on the files with no AWS credentials and no Cost Explorer charges:

```bash
mkdir -p data && scripts/export-ce-csv.sh 2026-09-01 2026-10-01 > data/2026-09.csv   # needs the AWS CLI and jq
uv run dto_tui.py --csv ./data --start 2026-09-01
```

The CSV format, the export script and the raw `aws ce` commands are described in [docs/csv-data.md](docs/csv-data.md). The files use the same format as DTO Explorer's `DTO_CSV_PATH`.

Start in a particular view from the command line:
```bash
uv run dto_tui.py --period custom --start 2026-07-01 --end 2026-09-30 \
  --group-by LINKED_ACCOUNT --filter REGION=us-east-1 --filter TAG:vpc=prod
uv run dto_tui.py --group-by DIRECTION --include-aws-internal --include-nat-volume
```
Filters for the same dimension are OR'd and different dimensions are AND'd. An empty tag value (`TAG:vpc=`) means untagged. Run `uv run dto_tui.py --help` for every option.

### Keys
| Key | Action |
|---|---|
| `[` / `]` | Previous / next period |
| `f` | Filters (account, region, direction, transfer type and, when the VPC tag exists, VPC) |
| `Enter` | Drill into the selected row |
| `Backspace` | Back out of the last drill-down |
| `x` | Clear filters |
| `/` | Search rows |
| `s`, or click a header | Sort |
| `e` | Export CSV to the current directory |
| `r` | Clear the cache and refresh (with `--csv`, re-read the files) |
| `d` | Light / dark theme |
| `?` | Help |
| `q` | Quit |

`Tab` moves between the period, group-by, **Include traffic within AWS** and **Include NAT volume** controls.

### Single account vs. AWS Organization
- **Single account:** use that account's credentials. The account filter shows just that one account.
- **Organization:** use credentials for the **management (payer) account** to see every linked account. Breaking down by account then shows each account by name.

## Configuration
Each option can also come from an environment variable, which the flag overrides.

| Flag | Variable | Default | Purpose |
|---|---|---|---|
| `--profile` | `DTO_AWS_PROFILE` | – | AWS profile; otherwise the standard boto3 chain (including `AWS_PROFILE`) |
| `--mock` | `DTO_MOCK` | off | Synthetic data instead of calling AWS |
| `--csv PATH` | `DTO_CSV_PATH` | – | Read usage from a CSV file or folder instead of calling AWS ([format](docs/csv-data.md)); not with `--mock` |
| `--cache-ttl` | `DTO_CACHE_TTL_SECONDS` | `3600` | Cache lifetime; `0` disables caching |
| `--tag-key` | `DTO_DEFAULT_TAG_KEY` | – | Tag key to group by initially (e.g. `vpc`) |
| `--vpc-tag-key` | `DTO_VPC_TAG_KEY` | `vpc` | Cost allocation tag that names the VPC; its values become the VPC filter |
| `--ce-region` | `DTO_CE_REGION` | `us-east-1` | Cost Explorer endpoint region |

`--include-aws-internal` and `--include-nat-volume` start with those switches on.

## AWS setup

### IAM permissions
```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["ce:GetCostAndUsage", "ce:GetDimensionValues", "ce:GetTags", "ce:GetCostCategories"],
    "Resource": "*"
  }]
}
```

### Cost
Each Cost Explorer request costs **$0.01**. One view makes about 12 requests on a cold cache. Responses are cached in memory for 1 hour (`--cache-ttl`). `r` clears the cache and fetches fresh data.

### Per-VPC breakdown
Cost Explorer has **no VPC dimension**. To get a per-VPC breakdown:
1. Tag resources that generate transfer charges (NAT gateways, load balancers, EC2 instances, etc.) with something like `vpc=<name>`. An existing `Name` tag works if your resources are named after their VPC.
2. Activate that tag as a **cost allocation tag** in Billing → Cost allocation tags. In an Organization, only the management account can do this. Data appears from the activation date onward.
3. Choose **VPC (tag: vpc)** as the breakdown, or start with `--tag-key vpc`.
4. To narrow every view to some VPCs, press `f` and pick them in the **VPC** column, or pass `--filter TAG:vpc=<value>`. **(untagged)** selects traffic billed to resources without the tag.

If the tag has another name, such as `Name`, pass `--vpc-tag-key Name` (or set `DTO_VPC_TAG_KEY`). The VPC column appears only when that tag key exists in the data, and loading its values costs one extra Cost Explorer request, cached like the rest.

A VPC filter covers only traffic billed to tagged resources. Some transfer has no VPC at all (CloudFront edge traffic, for example), and tags apply only from their activation date. Check **(untagged)** to see how much volume no VPC accounts for.

## How traffic is classified
The TUI discovers candidate usage types with `GetDimensionValues` and sums supported `UsageQuantity` meters in GB. It requests no cost metrics and filters to `RECORD_TYPE = Usage`, retaining zero-cost usage. Classification uses explicit patterns: an `In` or `Out` substring alone does not establish an internet boundary.

In the table, `[R-]` means an optional single billing-region prefix, not an arbitrary wildcard.

| Direction | Transfer type | Supported usage type pattern |
|---|---|---|
| Out | Internet Out | `[R-]DataTransfer-Out-Bytes`, including CloudFront viewer egress |
| In | Internet In | `[R-]DataTransfer-In-Bytes` |
| Out / In | Inter-Region Out / In | `<SRC>-<DST>-AWS-Out/In-Bytes`; single-prefix peering variants; `ABytes` variants with optional `-T1` / `-T2` suffix |
| Transit | Inter-AZ | `[R-]DataTransfer-Regional-Bytes`, `[R-]DataTransfer-xAZ-In/Out-Bytes`, `[R-]DataTransfer-AZ-In/Out-Bytes` |
| Transit | NAT Gateway | `[R-]NatGateway-Bytes` (processing) |
| Transit | To / From CloudFront | `[R-]CloudFront-Out-Bytes` / `[R-]CloudFront-In-Bytes` |

The Inter-AZ bucket retains its historical name; the AZ patterns can also describe same-AZ internal transfer. See [AWS transfer usage types](https://docs.aws.amazon.com/cur/latest/userguide/cur-data-transfers-charges.html) and [S3 billing codes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/aws-usage-report-understand.html).

### Internet traffic by default
The default table counts only Internet Out and Internet In. The internal-traffic switch adds supported internal meters to the table; NAT has its own switch. **Internet ingress/egress tiles and sparklines always use Internet In/Out**, regardless of these switches. Direction breakdowns can still include inter-region Out/In when internal traffic is enabled.

### Avoiding double-counting
A payload can have multiple billing observations. For example, a 100 GB internet download through a cross-AZ NAT path may have internet-transfer, NAT-processing and regional-transfer meters. Only its supported internet-transfer meter enters the default internet total.

- NAT processing is excluded by default and never enters internet tiles or sparklines.
- Supported regional, peering and CloudFront regional legs stay out of internet totals.
- S3-to-EC2 (`C3DataTransfer`), Glacier transitions (`S3G-DataTransfer`) and dual-layer encryption processing (`S3DSSE`) are excluded.
- CloudFront origin-forwarding `DataTransfer-Out-OBytes` is excluded: the origin can be inside or outside AWS, so the usage type alone cannot establish boundary direction. It must not be counted automatically as viewer egress or viewer ingress. See [CloudFront billing semantics](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/billing-and-usage-interpreting.html).
- Internet acceleration `DataTransfer-In/Out-ABytes` meters, including tier variants, are excluded. They can represent an additional billing meter for traffic already counted by ordinary transfer. This conservative policy can undercount when no authoritative ordinary meter is available. See [S3 acceleration pricing](https://aws.amazon.com/s3/pricing/).
- No deduplication based on equal quantities is attempted: unrelated transfers can have the same volume.

When internal or NAT meters are enabled, **the table total, shares and CSV export represent summed metered usage, not unique bytes**. Sending and receiving inter-region records, acceleration meters and processing records may overlap. Do not add that total to the internet tiles.

### Classification limits
The transfer panel always identifies the figures as billing-derived usage. It also shows a count of discovered unsupported or ambiguous usage types; hover over the panel to inspect their names. These candidates describe the current query period before account/region/tag filters; they are not a measured amount of missing traffic. With CSV input, discovery lists candidates across all loaded files.

Unknown types are excluded instead of being assigned to Other Out/In. The legacy Other Out/In export columns remain, with zero values, for compatibility. Excluded types are not recovered by enabling internal or NAT traffic.

**This is not a certified inventory of all internet bytes.** Discovery is limited to configured search patterns; some traffic may lack a usable billing meter. CloudFront uploads, external-origin paths, Global Accelerator premium meters and acceleration-only data need additional metadata and reconciliation. A zero excluded-candidate count does not prove completeness. These changes prevent known false inclusions; they do not reconstruct unique flows from aggregate billing records.

CSV inputs must use GB and non-overlapping datasets. The export (`e`) retains the columns `<breakdown>, label, gb, pct`, followed by `gb_<transfer type>`; it does not include the coverage warning or excluded-candidate list. Read these limits before using an exported total.

## Development
```bash
uv sync               # dev environment (.venv) with textual, boto3 and pytest
uv run pytest -q      # tests: classification, periods, summaries on mock data, headless UI runs
uv run dto_tui.py --mock
```

The script keeps the sections of the DTO Explorer backend it was ported from (periods, cache, Cost Explorer client, mock client, CSV client, models, DTO service), each labelled with its source file. `scripts/export-ce-csv.sh` and `docs/csv-data.md` come from DTO Explorer too. When changing classification or query logic there, port the change here too. CI (`.github/workflows/ci.yml`) runs the tests on Python 3.11 and 3.13 and checks that the script runs from its inline metadata.

The version lives in `pyproject.toml` and `__version__` in `dto_tui.py`, which must match. Dependencies are listed both in `pyproject.toml` and in the script's PEP 723 header.

## License
MIT (see [LICENSE](LICENSE)).
