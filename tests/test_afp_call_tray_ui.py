"""The requested AFP selector and the printer's mapped tray are independent."""
from afp.media import MediaIndex, media_row


def page(number, selectors, tray):
    return {
        "page_number": number, "medium_map": None, "status": "unresolved",
        "requested": {"call_tray_selectors": selectors, "call_tray_status": "declared" if selectors else "unresolved",
                      "call_tray_evidence": "MMC at byte 91"},
        "resolved": {"tray": tray, "stock_name": None},
    }


class Context:
    def progress(self, *_):
        pass

    def check_cancelled(self):
        pass


def test_media_query_filters_requested_hex_or_decimal_separately_from_profile():
    pages = [page(1, [3], "Drawer 8"), page(2, [8], "Drawer 3"), page(3, [], None)]

    def preflight(**_):
        return {"page_total": len(pages), "pages": pages, "status": "unresolved"}

    index = MediaIndex(preflight, Context())
    for selector in ("3", "0x03"):
        result = index.query({"filters": {"selector": selector, "tray": "8"}}, Context())
        assert [row["page_number"] for row in result["rows"]] == [1]
    row = media_row(pages[0])
    assert row["call_tray"] == "3 (0x03)"
    assert "call_tray_evidence" not in row
    assert media_row(pages[2])["call_tray"] == "Undetermined"


def test_raw_selectors_keep_their_unresolved_or_conflicting_status_visible():
    data = page(1, [3, 1], None)
    for status, label in (("unresolved", "Undetermined"), ("conflict", "Conflicting selectors")):
        data["requested"]["call_tray_status"] = status
        assert media_row(data)["call_tray"] == f"{label} · 3 (0x03), 1 (0x01)"


def test_unresolved_filter_includes_conflicting_raw_tray_even_with_a_profile_match():
    conflict = page(1, [1, 3], "Drawer 1")
    conflict["status"] = "pass"
    conflict["requested"]["call_tray_status"] = "conflict"
    declared = page(2, [3], "Drawer 3")
    declared["status"] = "pass"
    media = MediaIndex(lambda **_: {"pages": [conflict, declared], "page_total": 2, "status": "pass"}, Context())
    assert [row["page_number"] for row in media.query({"filters": {"unresolved_tray": True}}, Context())["rows"]] == [1]
    assert not media.query({"filters": {"unresolved": True}}, Context())["rows"]


def test_stale_media_error_does_not_interrupt_newer_query(qt_application):
    from afp.media_ui import MediaPanel
    from afp.workspace import table

    panel = MediaPanel(table)
    panel._query(0)
    stale = panel.sequence
    panel._query(0)
    current = panel.sequence
    assert not panel.interrupted("Old query failed", sequence=stale)
    assert panel.loading and panel.sequence == current
    panel.receive({"sequence": current, "offset": 0, "matched": 1, "rows": [media_row(page(1, [3], None))],
                   "status": "unresolved", "anchor_filtered": False, "total": 1}, 1)
    assert panel.model.rows[0]["call_tray"] == "3 (0x03)"
    panel.deleteLater()


def test_cancelled_media_lookup_clears_current_page_loading_message(qt_application):
    from afp.media_ui import MediaPanel
    from afp.workspace import table

    panel = MediaPanel(table)
    panel.available = True
    panel._query(0, 1)
    panel.follow(2, load=True)
    assert "Loading" in panel.page_evidence.text()
    panel.interrupted("Media lookup cancelled.")
    assert "Loading" not in panel.page_evidence.text()
    assert "cancelled" in panel.status.text()
    panel.deleteLater()
