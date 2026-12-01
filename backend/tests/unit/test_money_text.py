"""Text that money produces (D191, D192, D199): formula-safe CSV cells (the §14.5 corpus), an
activity sentence for every evidence event type with no amounts in any of them, and the
notification catalogue's money rows."""

from __future__ import annotations

import csv
import io
import re

import pytest

from app.core.csv_safe import rows_to_csv, safe_cell
from app.core.notification_types import CATEGORIES, Category, NotificationType, category
from app.models.workspace import ACTIVITY_TYPES
from app.services.monitoring import SUMMARY, SUMMARY_SYSTEM

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("raw", "safe"),
    [
        ('=HYPERLINK("http://evil","x")', '\'=HYPERLINK("http://evil","x")'),
        ("+1+1", "'+1+1"),
        ("-2+3", "'-2+3"),
        ("@SUM(A1:A2)", "'@SUM(A1:A2)"),
        ("\tcmd", "'\tcmd"),
        ("\rcmd", "'\rcmd"),
        ("Inventory tracker", "Inventory tracker"),
        ("", ""),
        ("a=b", "a=b"),  # only a leading character matters
        ("  =1+1", "'  =1+1"),  # leading spaces don't hide a formula
        ("\u00a0@SUM(A1)", "'\u00a0@SUM(A1)"),
        ("  plain", "  plain"),
        ("1500.50", "1500.50"),
        ("bell\x07 and nul\x00", "bell and nul"),  # control characters dropped
    ],
)
def test_csv_cells_are_inert(raw: str, safe: str) -> None:
    assert safe_cell(raw) == safe


def test_csv_rows_round_trip_with_quotes_and_commas() -> None:
    text = "".join(rows_to_csv(("A", "B"), [("=1,2", 'say "hi"'), ("x", "100.00")]))
    rows = list(csv.reader(io.StringIO(text)))
    assert rows == [["A", "B"], ["'=1,2", 'say "hi"'], ["x", "100.00"]]
    assert text.endswith("\r\n")


def test_every_activity_type_has_a_sentence_without_amounts() -> None:
    assert set(SUMMARY) == set(ACTIVITY_TYPES)
    assert set(SUMMARY_SYSTEM) <= set(ACTIVITY_TYPES)
    for sentence in [*SUMMARY.values(), *SUMMARY_SYSTEM.values()]:
        assert not re.search(r"৳|\d|paisa|\bshares?\b|rating|reason|\bstars?\b", sentence), sentence
        sentence.format(actor="Arif", subject="Nusrat")  # only these two fields


def test_money_notifications_have_their_section_12_rows() -> None:
    expected = {
        NotificationType.MILESTONE_SUBMITTED: Category.MILESTONE_REVIEW,
        NotificationType.AUTO_APPROVAL_SOON: Category.MILESTONE_REVIEW,
        NotificationType.MILESTONE_APPROVED: Category.MILESTONE_DECISION,
        NotificationType.MILESTONE_CHANGES_REQUESTED: Category.MILESTONE_DECISION,
        NotificationType.MILESTONE_AUTO_APPROVED: Category.MILESTONE_DECISION,
        NotificationType.PAYMENT_RELEASED: Category.PAYMENTS,
        NotificationType.PAYMENT_REWARD: Category.PAYMENTS,
        NotificationType.PAYMENT_PENALTY: Category.PAYMENTS,
        NotificationType.PAYMENTS_RELEASED_CLIENT: Category.PAYMENTS,
        NotificationType.SPLIT_PROPOSED: Category.SPLITS,
        NotificationType.SPLIT_OBJECTION: Category.SPLITS,
        NotificationType.DISPUTE_OPENED: Category.DISPUTES,
        NotificationType.MILESTONE_WAITING_FUNDING: Category.FUNDING,
    }
    for kind, row in expected.items():
        assert category(kind) is row
    # D192: in-app only for splits and funding; email on by default for the rest.
    for row in (Category.SPLITS, Category.FUNDING):
        assert (CATEGORIES[row].in_app, CATEGORIES[row].email_available) == (True, False)
    for row in (Category.MILESTONE_REVIEW, Category.MILESTONE_DECISION, Category.PAYMENTS,
                Category.DISPUTES):  # fmt: skip
        assert (CATEGORIES[row].in_app, CATEGORIES[row].email) == (True, True)
