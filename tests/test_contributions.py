from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update_contributions as chart

NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def record(repository="someone/project", merged_at="2026-12-01T12:00:00Z", number=1):
    return {"repository": repository, "merged_at": merged_at, "number": number, "title": "A fix", "url": f"https://github.com/{repository}/pull/{number}"}


def search_item(number):
    return {"id": number, "number": number, "title": "A fix", "repository_url": "https://api.github.com/repos/someone/project", "user": {"login": "jgera"}, "pull_request": {"merged_at": "2026-12-01T12:00:00Z", "html_url": f"https://github.com/someone/project/pull/{number}"}}


class ContributionTests(unittest.TestCase):
    def test_pagination_does_not_drop_later_results(self):
        responses = [{"total_count": 101, "incomplete_results": False, "items": [search_item(i) for i in range(1, 101)]}, {"total_count": 101, "incomplete_results": False, "items": [search_item(101)]}]
        with patch.object(chart, "api_get", side_effect=responses) as api:
            self.assertEqual(len(chart.fetch_pull_requests()), 101)
            self.assertIn("page=2", api.call_args_list[-1].args[0])

    def test_incomplete_results_are_rejected(self):
        with patch.object(chart, "api_get", return_value={"total_count": 1, "incomplete_results": True, "items": []}):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                chart.fetch_pull_requests()

    def test_owned_repositories_are_rejected(self):
        item = search_item(1)
        item["repository_url"] = "https://api.github.com/repos/Jgera/example"
        with patch.object(chart, "api_get", return_value={"total_count": 1, "incomplete_results": False, "items": [item]}):
            with self.assertRaisesRegex(ValueError, "owned"):
                chart.fetch_pull_requests()

    def test_last_30_days_uses_merge_timestamp_and_utc_boundary(self):
        boundary = NOW - timedelta(days=30)
        records = [record(merged_at=boundary.isoformat()), record(merged_at=(boundary - timedelta(seconds=1)).isoformat(), number=2)]
        summary = chart.summarize(records, {}, NOW)
        self.assertEqual(summary["merged"], 2)
        self.assertEqual(summary["merged_30_days"], 1)
        self.assertEqual(summary["categories"], {"Other": 2})

    def test_same_time_merges_are_all_counted(self):
        records = [record("one/repo"), record("two/repo", number=2)]
        _, series = chart.cumulative_series(records, {"one/repo": "Tools"}, NOW)
        self.assertEqual(series[0][1], {})
        self.assertEqual(series[-1][1], {"Tools": 1, "Other": 1})
        self.assertEqual(sum(series[-1][1].values()), 2)

    def test_empty_and_single_record_charts_have_valid_xml(self):
        for records in ([], [record()]):
            summary = chart.summarize(records, {"someone/project": "Tools & software"}, NOW)
            svg = chart.chart_svg(summary, {"someone/project": "Tools & software"}, NOW)
            ET.fromstring(svg)
            self.assertNotIn("\u2014", svg)
        self.assertIn("1 merged pull request,", svg)
        self.assertIn("Tools &amp; software", svg)

    def test_future_merge_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "future"):
            chart.summarize([record(merged_at=(NOW + timedelta(seconds=1)).isoformat())], {}, NOW)


if __name__ == "__main__":
    unittest.main()
