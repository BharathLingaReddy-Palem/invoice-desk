from datetime import date
from unittest.mock import Mock

import pytest

from invoice_desk.extract import ExtractionUnavailable, SAMPLES
from invoice_desk.hosted import process_job


TODAY = date(2026, 12, 8)


def test_requested_deletion_never_resubmits_the_document():
    cloud = Mock()
    engine = Mock()
    row = {"id": 1, "delete_requested": True}
    process_job(cloud, engine, row, lambda: TODAY)
    cloud.delete.assert_called_once_with(row)
    cloud.document.assert_not_called()
    engine.extract.assert_not_called()


def test_damaged_pdf_is_rejected_before_inference():
    cloud = Mock()
    engine = Mock()
    row = {"id": 1, "delete_requested": False, "attempts": 1}
    cloud.document.return_value = b"%PDF-1.7\ndamaged"
    process_job(cloud, engine, row, lambda: TODAY)
    updated = cloud.finish.call_args.args[1]
    assert updated["status"] == "REJECTED"
    assert "unlocked, readable PDF" in updated["rejection_reason"]
    engine.extract.assert_not_called()


@pytest.mark.parametrize("attempt", [1, 3])
def test_provider_failure_retries_then_leaves_an_invoice_for_review(attempt):
    cloud = Mock()
    engine = Mock(model="Test provider")
    row = {"id": 1, "delete_requested": False, "attempts": attempt, "sha256": "mock"}
    cloud.document.return_value = (SAMPLES / "01-harbor-stationery.pdf").read_bytes()
    engine.extract.side_effect = ExtractionUnavailable("Test provider unavailable")
    process_job(cloud, engine, row, lambda: TODAY)
    if attempt < 3:
        cloud.retry.assert_called_once_with(row)
        cloud.finish.assert_not_called()
    else:
        updated = cloud.finish.call_args.args[1]
        assert updated["status"] == "NEEDS_HUMAN_REVIEW"
        assert "EXTRACTION_UNAVAILABLE" in updated["reason_codes"]
        cloud.retry.assert_not_called()
