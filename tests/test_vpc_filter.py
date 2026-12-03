"""VPC filter: a cost allocation tag names the VPC (Cost Explorer has no VPC dimension)."""

import asyncio
from datetime import date

import boto3
import pytest
from botocore.stub import Stubber

from dto_tui import (
    UNTAGGED,
    Cache,
    CostExplorer,
    CsvCostExplorerClient,
    DtoApp,
    DtoService,
    MockCostExplorerClient,
    ViewState,
    parse_args,
)

TODAY = date(2026, 10, 26)
CSV = """\
date,linked_account,usage_type,region,service,tag:vpc,usage_quantity
2026-09-01,111111111111,USE1-DataTransfer-Out-Bytes,us-east-1,EC2 - Other,vpc-a,10
2026-09-02,111111111111,USE1-DataTransfer-Out-Bytes,us-east-1,EC2 - Other,vpc-b,5
2026-09-03,111111111111,USE1-DataTransfer-Out-Bytes,us-east-1,EC2 - Other,,20
"""


class CountingClient(MockCostExplorerClient):
    def __init__(self) -> None:
        super().__init__()
        self.tag_calls: list[str | None] = []

    def get_tags(self, TimePeriod: dict, TagKey: str | None = None, **kw):
        self.tag_calls.append(TagKey)
        return super().get_tags(TimePeriod, TagKey=TagKey, **kw)


def _csv_service(tmp_path, text=CSV, **kw) -> DtoService:
    path = tmp_path / "usage.csv"
    path.write_text(text)
    client = CsvCostExplorerClient(path)
    return DtoService(CostExplorer(client), Cache(0), source="csv", dimensions=client.dimensions, **kw)


def test_tag_values_pages_and_drops_empty():
    client = boto3.client("ce", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
    stub = Stubber(client)
    period = {"Start": "2026-09-01", "End": "2026-10-01"}
    stub.add_response("get_tags", {"Tags": ["vpc-b", ""], "NextPageToken": "t", "ReturnSize": 2, "TotalSize": 3}, {"TimePeriod": period, "TagKey": "vpc"})
    stub.add_response("get_tags", {"Tags": ["vpc-a"], "ReturnSize": 1, "TotalSize": 3}, {"TimePeriod": period, "TagKey": "vpc", "NextPageToken": "t"})
    with stub:
        assert CostExplorer(client).tag_values("vpc", date(2026, 9, 1), date(2026, 10, 1)) == ["vpc-a", "vpc-b"]
        stub.assert_no_pending_responses()


def test_meta_loads_vpc_values_with_one_request():
    client = CountingClient()
    meta = DtoService(CostExplorer(client), Cache(0), source="mock").meta(today=TODAY)
    assert meta.vpc_tag_key == "vpc" and meta.vpc_dim == "TAG:vpc"
    assert meta.vpc_values == ["vpc-core-euc1", "vpc-core-use1", "vpc-dr-usw2", "vpc-edge-apse1", "vpc-edge-euw1"]
    assert client.tag_calls == [None, "vpc"]
    assert {o.value: o.label for o in meta.group_by_options}["TAG:vpc"] == "VPC (tag: vpc)"


def test_meta_without_vpc_tag_makes_no_extra_request():
    client = CountingClient()
    meta = DtoService(CostExplorer(client), Cache(0), source="mock", vpc_tag_key="Name").meta(today=TODAY)
    assert meta.vpc_tag_key is None and meta.vpc_dim is None and meta.vpc_values == []
    assert client.tag_calls == [None]


def test_custom_vpc_tag_key(tmp_path):
    meta = _csv_service(tmp_path, CSV.replace("tag:vpc", "tag:Name"), vpc_tag_key="Name").meta(today=TODAY)
    assert meta.vpc_dim == "TAG:Name" and meta.vpc_values == ["vpc-a", "vpc-b"]


def test_csv_vpc_filter_totals(tmp_path):
    svc = _csv_service(tmp_path)
    assert svc.meta(today=TODAY).vpc_values == ["vpc-a", "vpc-b"]
    total = lambda f: svc.summary("month", date(2026, 9, 1), None, "REGION", f, today=TODAY).total_gb  # noqa: E731
    assert total({"TAG:vpc": ["vpc-a"]}) == pytest.approx(10)
    assert total({"TAG:vpc": ["vpc-a", ""]}) == pytest.approx(30)
    assert total({"TAG:vpc": [""]}) == pytest.approx(20)


def test_parse_args_vpc_tag_key(monkeypatch):
    monkeypatch.delenv("DTO_VPC_TAG_KEY", raising=False)
    assert parse_args(["--mock"]).vpc_tag_key == "vpc"
    assert parse_args(["--mock", "--vpc-tag-key", "Name"]).vpc_tag_key == "Name"
    monkeypatch.setenv("DTO_VPC_TAG_KEY", "network")
    assert parse_args(["--mock"]).vpc_tag_key == "network"


def _run(app: DtoApp, body) -> None:
    async def run() -> None:
        async with app.run_test(size=(160, 50)) as pilot:

            async def settle() -> None:
                await app.workers.wait_for_complete()
                await pilot.pause()

            await settle()
            await body(app, pilot, settle)

    asyncio.run(run())


def test_app_vpc_filter_dialog():
    """Selecting a VPC and (untagged) in the dialog filters on both, same as --filter TAG:vpc=..."""
    service = DtoService(CostExplorer(MockCostExplorerClient()), Cache(3600), source="mock")

    async def body(app, pilot, settle) -> None:
        await pilot.press("f")
        await pilot.pause()
        lists = {c.id: c for c in app.screen.query("SelectionList")}
        assert "f-TAG_vpc" in lists
        vpc = lists["f-TAG_vpc"]
        assert [str(vpc.get_option_at_index(i).prompt) for i in range(vpc.option_count)][-1] == UNTAGGED
        vpc.select("vpc-core-euc1")
        vpc.select("")
        app.screen.query_one("#apply").press()
        await settle()
        assert app.state.filters == {"TAG:vpc": ["vpc-core-euc1", ""]}
        expected = service.summary("month", TODAY, None, app.state.group_by, {"TAG:vpc": ["vpc-core-euc1", ""]}).total_gb
        assert app.summary.total_gb == pytest.approx(expected)
        line = str(app.query_one("#filters-line").render())
        assert "VPC" in line and "vpc-core-euc1 | (untagged)" in line

    _run(DtoApp(service, ViewState(anchor=TODAY)), body)


def test_app_no_vpc_column_without_tag(tmp_path):
    svc = _csv_service(tmp_path, "date,usage_type,usage_quantity\n2026-09-01,USE1-DataTransfer-Out-Bytes,4\n")

    async def body(app, pilot, settle) -> None:
        await pilot.press("f")
        await pilot.pause()
        assert [c.id for c in app.screen.query("SelectionList")] == ["f-DIRECTION", "f-TRANSFER_TYPE"]

    _run(DtoApp(svc, ViewState(anchor=date(2026, 9, 1))), body)
