# -*- coding: utf-8 -*-
import pytest
from unittest.mock import AsyncMock, patch

from tools import connection_recovery as cr
from tools.instance_router import DiscoverySnapshot, InstanceRoutingError, ResolvedInstance


def _inst(selector, port, doc):
    return ResolvedInstance(selector=selector, numeric_alias=str(port - 48883), port=port,
                            base_url="http://127.0.0.1:{}/revit_mcp".format(port),
                            document_title=doc, revit_version="2026")


@pytest.fixture(autouse=True)
def clear_memory():
    cr._last_document.clear()


async def test_moved_selector_follows_same_model():
    cr.remember(_inst("A", 48884, "JRMR-A-Main"))
    snapshot = DiscoverySnapshot(instances=(_inst("B", 48885, "JRMR-A-Main"), _inst("C", 48886, "Other")))
    error = InstanceRoutingError("Revit instance selector 'A' is unavailable in the current discovery snapshot.", snapshot)
    target, note = await cr.recover("A", error, delay=0)
    assert target.selector == "B" and "same model" in note


async def test_moved_selector_with_two_copies_is_not_guessed():
    cr.remember(_inst("A", 48884, "M"))
    snapshot = DiscoverySnapshot(instances=(_inst("B", 48885, "M"), _inst("C", 48886, "M")))
    error = InstanceRoutingError("Revit instance selector 'A' is unavailable ...", snapshot)
    target, note = await cr.recover("A", error, delay=0)
    assert target is None and note.startswith("Error:")


async def test_no_revit_retries_once_and_uses_the_one_that_came_up():
    error = InstanceRoutingError("No healthy Revit instances found.", DiscoverySnapshot())
    later = DiscoverySnapshot(instances=(_inst("A", 48884, "M"),))
    with patch.object(cr, "discover_snapshot", AsyncMock(return_value=later)) as scan:
        target, note = await cr.recover(None, error, delay=0)
    assert scan.await_count == 1 and target.selector == "A"


async def test_no_revit_still_none_says_so():
    error = InstanceRoutingError("No healthy Revit instances found.", DiscoverySnapshot())
    with patch.object(cr, "discover_snapshot", AsyncMock(return_value=DiscoverySnapshot())), \
         patch.object(cr, "revit_process_running", return_value=True):
        target, note = await cr.recover(None, error, delay=0)
    assert target is None and "still be loading" in note


async def test_ambiguous_is_not_retried():
    error = InstanceRoutingError("Multiple Revit instances are active; specify which instance to use.")
    with patch.object(cr, "discover_snapshot", AsyncMock()) as scan:
        target, _ = await cr.recover(None, error, delay=0)
    assert target is None and scan.await_count == 0
