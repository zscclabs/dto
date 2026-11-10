"""Internet boundary regressions: billing meters are not unique network flows."""

import asyncio
from datetime import date

import pytest

from dto_tui import Cache, CostExplorer, CsvCostExplorerClient, DtoApp, DtoService, ViewState, classify


@pytest.mark.parametrize("usage_type", [
    "USE1-C3DataTransfer-Out-Bytes", "USE1-C3DataTransfer-In-Bytes",
    "USE1-S3G-DataTransfer-Out-Bytes", "USE1-S3G-DataTransfer-In-Bytes",
    "USE1-S3DSSE-Out-Bytes", "USE1-S3DSSE-In-Bytes",
    "US-DataTransfer-Out-OBytes", "US-DataTransfer-In-OBytes",
    "USE1-DataTransfer-Out-ABytes", "USE1-DataTransfer-In-ABytes-T1",
    "USE1-CloudFront-Out-ABytes", "NewService-Out-Bytes",
])
def test_ambiguous_or_processing_meters_are_not_counted(usage_type):
    assert classify(usage_type) is None


def test_internet_boundary_excludes_internal_and_duplicate_meters(tmp_path):
    path = tmp_path / "usage.csv"
    quantities = {
        "USE1-DataTransfer-Out-Bytes": 100,
        "USE1-DataTransfer-In-Bytes": 40,
        "US-DataTransfer-Out-Bytes": 200,
        "USE1-NatGateway-Bytes": 140,
        "USE1-DataTransfer-Regional-Bytes": 280,
        "USE1-AWS-Out-Bytes": 50,
        "USE1-AWS-In-Bytes": 50,
        "USE1-CloudFront-Out-Bytes": 200,
        "USE1-CloudFront-In-Bytes": 30,
        "USE1-C3DataTransfer-Out-Bytes": 100,
        "US-DataTransfer-Out-OBytes": 30,
        "USE1-DataTransfer-Out-ABytes": 100,
        "USE1-USW2-AWS-Out-ABytes-T1": 50,
        "USE1-DataTransfer-xAZ-Out-Bytes": 80,
    }
    path.write_text("date,usage_type,usage_quantity\n" + "".join(
        f"2026-09-01,{ut},{gb}\n" for ut, gb in quantities.items()
    ))
    svc = DtoService(CostExplorer(CsvCostExplorerClient(path)), Cache(3600), source="csv")
    for group in ("USAGE_TYPE", "DIRECTION", "TRANSFER_TYPE"):
        s = svc.summary("month", date(2026, 9, 1), None, group, {}, today=date(2026, 10, 26))
        assert (s.egress_gb, s.ingress_gb, s.transit_gb) == (300, 40, 0)
        assert s.total_gb == 340
        assert "US-DataTransfer-Out-OBytes" in s.excluded_usage_types
        assert "USE1-DataTransfer-Out-ABytes" in s.excluded_usage_types
        assert sum(r.gb for r in s.rows) == 340
        assert sum(sum(p.values.values()) for p in s.volume_series) == 340
        assert s.prev_total_gb == 0
    for internal, nat in ((False, True), (True, False), (True, True)):
        s = svc.summary("month", date(2026, 9, 1), None, "TRANSFER_TYPE", {},
                        include_aws_internal=internal, include_nat_volume=nat, today=date(2026, 10, 26))
        assert (s.internet_egress_gb, s.internet_ingress_gb) == (300, 40)
        assert (s.prev_internet_egress_gb, s.prev_internet_ingress_gb) == (0, 0)
        assert s.total_gb > 340


def test_previous_usage_is_preserved_when_current_period_has_no_supported_meters(tmp_path):
    path = tmp_path / "usage.csv"
    path.write_text("date,usage_type,usage_quantity\n"
                    "2026-09-01,New-Out-Bytes,999\n"
                    "2026-08-01,USE1-DataTransfer-Out-Bytes,25\n")
    svc = DtoService(CostExplorer(CsvCostExplorerClient(path)), Cache(0), source="csv")
    s = svc.summary("month", date(2026, 9, 1), None, "TRANSFER_TYPE", {}, today=date(2026, 10, 26))
    assert s.total_gb == 0
    assert s.prev_total_gb == s.prev_internet_egress_gb == 25
    assert s.excluded_usage_types == ["New-Out-Bytes"]


@pytest.mark.parametrize("usage_type,expected", [
    ("USE1-AWS-Out-Bytes", "Inter-Region Out"),
    ("USE1-AWS-In-Bytes", "Inter-Region In"),
    ("USE1-USW2-AWS-Out-ABytes-T1", "Inter-Region Out"),
    ("USE1-USW2-AWS-In-ABytes-T2", "Inter-Region In"),
    ("USE1-DataTransfer-xAZ-Out-Bytes", "Inter-AZ"),
    ("USE1-DataTransfer-xAZ-In-Bytes", "Inter-AZ"),
    ("USE1-CloudFront-In-Bytes", "From CloudFront"),
])
def test_known_internal_meters_have_explicit_rules(usage_type, expected):
    assert classify(usage_type) == expected


def test_ui_reports_exclusions_and_keeps_internet_charts_stable(tmp_path):
    path = tmp_path / "usage.csv"
    path.write_text("date,usage_type,usage_quantity\n"
                    "2026-09-01,USE1-DataTransfer-Out-Bytes,100\n"
                    "2026-09-01,USE1-DataTransfer-In-Bytes,40\n"
                    "2026-09-01,USE1-AWS-Out-Bytes,50\n"
                    "2026-09-01,USE1-NatGateway-Bytes,140\n"
                    "2026-09-01,US-DataTransfer-Out-OBytes,30\n")
    svc = DtoService(CostExplorer(CsvCostExplorerClient(path)), Cache(3600), source="csv")

    async def run():
        app = DtoApp(svc, ViewState(anchor=date(2026, 9, 1)))
        async with app.run_test(size=(160, 50)) as pilot:
            async def settle():
                await app.workers.wait_for_complete()
                await pilot.pause()

            await settle()
            initial_tiles = [str(app.query_one(w).render()) for w in ("#kpi-egress", "#kpi-ingress")]
            initial_charts = [list(app.query_one(w).data) for w in ("#spark-out", "#spark-in")]
            assert "1 discovered usage types excluded" in str(app.query_one("#types").render())
            assert "US-DataTransfer-Out-OBytes" in app.query_one("#types").tooltip
            app.query_one("#aws-internal").value = True
            await settle()
            app.query_one("#nat").value = True
            await settle()
            assert app.summary.total_gb == 330
            assert [str(app.query_one(w).render()) for w in ("#kpi-egress", "#kpi-ingress")] == initial_tiles
            assert [list(app.query_one(w).data) for w in ("#spark-out", "#spark-in")] == initial_charts

    asyncio.run(run())
