from __future__ import annotations

from datetime import date

from clinical_monitor.config import Settings
from clinical_monitor.sources.fda import FDASource


def test_parse_feed_rows_for_notification_page_extracts_expected_columns() -> None:
    source = FDASource(Settings())
    feed = source._feeds()[0]
    html = """
    <html>
      <body>
        <time>05/08/2026</time>
        <table>
          <thead>
            <tr><th>Webpage</th><th>Description</th><th>Date</th></tr>
          </thead>
          <tbody>
            <tr>
              <td><a href="/drugs/resources-information-approved-drugs/fda-approves-example-drug">FDA approves ExampleDrug for Example Cancer</a></td>
              <td>On May 8, 2026, the Food and Drug Administration approved ExampleDrug (Example Brand, Example Sponsor) for adults with Example Cancer.</td>
              <td>5/8/2026</td>
            </tr>
          </tbody>
        </table>
      </body>
    </html>
    """

    rows = source._parse_feed_rows(feed, html)

    assert len(rows) == 1
    assert rows[0]["Webpage"] == "FDA approves ExampleDrug for Example Cancer"
    assert rows[0]["detail_url"] == "https://www.fda.gov/drugs/resources-information-approved-drugs/fda-approves-example-drug"
    assert rows[0]["event_date"] == date(2026, 5, 8)


def test_map_row_for_ongoing_accelerated_approval_extracts_expected_fields() -> None:
    source = FDASource(Settings())
    feed = source._feeds()[1]
    row = {
        "Drug Name": "ExampleDrug (example-generic)",
        "Accelerated Approval (AA) Indication": "Treatment of adult patients with Example Cancer.",
        "AA Date": "5/8/2026",
        "AA Post-Marketing Requirement": "Complete confirmatory trial Example-301.",
        "Original Projected Completion 1": "12/31/2028",
        "detail_url": "https://www.fda.gov/drugs/resources-information-approved-drugs/fda-grants-accelerated-approval-exampledrug",
        "event_date": date(2026, 5, 8),
    }

    record = source._map_row(feed, row, page_updated=date(2026, 5, 1))

    assert record.source == "fda"
    assert record.source_record_id == "ongoing_cancer_accelerated_approvals:fda-grants-accelerated-approval-exampledrug"
    assert record.registry_number is None
    assert record.disclosure_number is None
    assert record.title == "Ongoing Cancer Accelerated Approval: ExampleDrug (example-generic) - Treatment of adult patients with Example Cancer."
    assert record.drug == "ExampleDrug (example-generic)"
    assert record.indication == "Treatment of adult patients with Example Cancer."
    assert record.first_published_date == date(2026, 5, 8)
    assert record.last_updated_date == date(2026, 5, 1)
    assert record.detail_url == "https://www.fda.gov/drugs/resources-information-approved-drugs/fda-grants-accelerated-approval-exampledrug"
    assert "Post-marketing requirement: Complete confirmatory trial Example-301." in (record.protocol_summary or "")
    assert "Original projected completion: 12/31/2028" in (record.protocol_summary or "")
    assert record.raw_hash