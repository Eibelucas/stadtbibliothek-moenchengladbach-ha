"""Parser tests that do not require a Home Assistant installation."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import importlib.util
from pathlib import Path
import sys
import types
import unittest

from bs4 import BeautifulSoup


COMPONENT = (
    Path(__file__).parents[1]
    / "custom_components"
    / "stadtbibliothek_moenchengladbach"
)
PACKAGE = "stadtbibliothek_api_tests"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(COMPONENT)]
sys.modules[PACKAGE] = package

for module_name in ("const", "api"):
    spec = importlib.util.spec_from_file_location(
        f"{PACKAGE}.{module_name}", COMPONENT / f"{module_name}.py"
    )
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)

api = sys.modules[f"{PACKAGE}.api"]


class LibraryParserTests(unittest.TestCase):
    """Cover formats observed on Axiell account and detail pages."""

    def setUp(self) -> None:
        self.client = api.LibraryClient(None, "user", "password")

    def test_fee_items_and_total(self) -> None:
        soup = BeautifulSoup(
            """
            <div class="portlet-charges">
              <ul>
                <li class="fee-item"><span class="description">Mahngebühr</span>2,50 €</li>
                <li class="fee-item"><span class="description">Ersatz</span>1,50 €</li>
              </ul>
              <div class="charges-total">Gesamt: 4,00 €</div>
            </div>
            """,
            "html.parser",
        )
        items = tuple(self.client._parse_fee_items(soup))

        self.assertEqual([item.amount for item in items], [Decimal("2.50"), Decimal("1.50")])
        self.assertEqual(self.client._parse_fees(soup, items), Decimal("4.00"))

    def test_amount_formats(self) -> None:
        self.assertEqual(
            self.client._amounts("1.234,56 € und 2.50 €"),
            [Decimal("1234.56"), Decimal("2.50")],
        )

    def test_mixed_availability_is_available(self) -> None:
        soup = BeautifulSoup(
            '<div class="availability">1 verfügbar, 2 ausgeliehen</div>',
            "html.parser",
        )

        available, _ = self.client._parse_availability(soup)

        self.assertIs(available, True)

    def test_negative_availability(self) -> None:
        soup = BeautifulSoup(
            '<div class="availability">nicht verfügbar</div>', "html.parser"
        )

        available, _ = self.client._parse_availability(soup)

        self.assertIs(available, False)

    def test_cookie_challenge(self) -> None:
        challenge = """
        <script>
        var p=15; var s=3;
        if ((s >> 0) & 1) p += 2 * 3; else p -= 1 * 1;
        document.cookie="arena="+n+"*"+p/n+":"+s+":1:2";
        function leastFactor(n) { return n; }
        </script>
        """

        self.assertEqual(
            self.client._solve_cookie_challenge(challenge),
            ("arena", "3*7:3:1:2"),
        )

    def test_close_detaches_home_assistant_session(self) -> None:
        class Session:
            closed = False
            detached = False

            def detach(self) -> None:
                self.detached = True

        session = Session()
        client = api.LibraryClient(session, "user", "password")

        asyncio.run(client.async_close())

        self.assertTrue(session.detached)

    def test_detail_requests_are_limited(self) -> None:
        items = [
            api.LibraryWishlistItem(
                key=str(index),
                record_id=None,
                title=f"Medium {index}",
                author=None,
                media_type=None,
                detail_url=f"https://example.test/{index}",
                available=None,
                availability_text=None,
            )
            for index in range(8)
        ]
        requested: list[str] = []

        async def get_detail(url: str) -> BeautifulSoup:
            requested.append(url)
            return BeautifulSoup(
                '<div class="availability">verfügbar</div>', "html.parser"
            )

        self.client._async_get_absolute_url = get_detail
        result = asyncio.run(self.client._async_fill_availability(items))

        self.assertEqual(len(requested), 5)
        self.assertEqual(sum(item.available is True for item in result), 5)

    def test_extract_holdings_ajax_url(self) -> None:
        html = r"""
        <script>
        Wicket.Event.add(window,"domready",function(event){
          var wcall=wicketAjaxGet("https://moenchengladbach.arena.axiell.de/results?p_p_id\x3dcrDetailWicket_WAR_arenaportlet\x26p_p_lifecycle\x3d2\x26p_p_resource_id\x3d%2FcrDetailWicket%2F%3Fwicket%3Ainterface%3D%3A0%3ArecordPanel%3AholdingsPanel%3A%3AIBehaviorListener%3A0%3A");
        });
        </script>
        """
        url = self.client._extract_holdings_ajax_url(html)
        self.assertIsNotNone(url)
        assert url is not None
        self.assertIn("p_p_id=crDetailWicket_WAR_arenaportlet", url)
        self.assertIn("holdingsPanel", url)
        self.assertNotIn(r"\x3d", url)

    def test_parse_holdings_ajax_with_branch_filter(self) -> None:
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <ajax-response><component id="id1"><![CDATA[
        <div class="arena-holding-hyper-container">
          <div class="arena-holding-container">
            <a><span class="arena-holding-link">Zentralbibliothek</span></a>
          </div>
          <div class="arena-holding-child-container">
            <div class="arena-row">
              <div class="arena-holding-department"><span class="arena-value">Zentralbibliothek</span></div>
              <div class="arena-holding-shelf-mark"><span class="arena-value">mangas Dr. St - UG Regal 25</span></div>
              <div class="arena-availability-right"><span class="availableForLoan">ausleihbar</span></div>
            </div>
          </div>
        </div>
        <div class="arena-holding-hyper-container">
          <div class="arena-holding-container">
            <a><span class="arena-holding-link">Stadtteilbibliothek Rheydt</span></a>
          </div>
          <div class="arena-holding-child-container">
            <div class="arena-row">
              <div class="arena-holding-department"><span class="arena-value">Stadtteilbibliothek Rheydt</span></div>
              <div class="arena-holding-shelf-mark"><span class="arena-value">Jugend Regal 2</span></div>
              <div class="arena-availability-right"><span class="onLoan">ausgeliehen bis 20.12.2026</span></div>
            </div>
          </div>
        </div>
        ]]></component></ajax-response>
        """
        client = api.LibraryClient(
            None,
            "user",
            "password",
            excluded_branches={"Stadtteilbibliothek Rheydt"},
        )
        holdings = asyncio.run(client._async_parse_holdings_ajax(xml))

        self.assertEqual(len(holdings), 2)
        self.assertEqual(holdings[0].branch, "Zentralbibliothek")
        self.assertEqual(holdings[0].shelf_mark, "mangas Dr. St - UG Regal 25")
        self.assertIs(holdings[0].available, True)
        self.assertFalse(holdings[0].excluded)
        self.assertTrue(holdings[1].excluded)
        self.assertIs(holdings[1].available, False)

        available, summary = client._summarize_holdings(holdings)
        self.assertIs(available, True)
        assert summary is not None
        self.assertIn("UG Regal 25", summary)
        self.assertNotIn("Rheydt", summary)

    def test_parse_search_results_and_total_hits(self) -> None:
        soup = BeautifulSoup(
            """
            <div class="arena-results-hits">1-10 von 12</div>
            <div class="arena-record">
              <span class="arena-record-id">f1b69371-9495-4141-8450-b3cc8ef776f9</span>
              <div class="arena-record-cover">
                <img src="/o/arena-portlet/portletResources?resource=resourceCover&amp;recordId=f1b69371"/>
              </div>
              <div class="arena-record-details">
                <span class="mediaclass-label">Buch</span>
                <div class="arena-record-title">
                  <a href="/results?p_p_id=crDetailWicket_WAR_arenaportlet"><span>Dr. Stone. 1., Stone World</span></a>
                </div>
                <div class="arena-record-author"><span class="arena-value">Inagaki, Riichirō</span></div>
                <div class="arena-record-year"><span class="arena-value">2019</span></div>
                <div class="arena-record-shelf"><span class="arena-value">mangas Dr. St</span></div>
                <div class="arena-record-media"><span class="arena-value">Buch</span></div>
                <div class="arena-record-edition"><span class="arena-value">7. Aufl</span></div>
              </div>
            </div>
            """,
            "html.parser",
        )
        self.assertEqual(self.client._parse_total_hits(soup), 12)
        items = self.client._parse_search_results(soup)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item.record_id, "f1b69371-9495-4141-8450-b3cc8ef776f9")
        self.assertEqual(item.title, "Dr. Stone. 1., Stone World")
        self.assertEqual(item.author, "Inagaki, Riichirō")
        self.assertEqual(item.shelf_mark, "mangas Dr. St")
        self.assertEqual(item.year, "2019")
        self.assertTrue(item.cover_url and item.cover_url.startswith("https://"))
        self.assertTrue(item.detail_url and "crDetailWicket" in item.detail_url)

    def test_select_branch_option_matches_pickup_branch(self) -> None:
        soup = BeautifulSoup(
            """
            <select name="branch">
              <option value="2">Stadtteilbibliothek Rheydt</option>
              <option value="1">Zentralbibliothek</option>
            </select>
            """,
            "html.parser",
        )
        select_el = soup.select_one("select")
        assert select_el is not None
        value = self.client._select_branch_option(
            select_el, "Zentralbibliothek Carl Brandts Haus"
        )
        self.assertEqual(value, "1")

    def test_merge_wishlists_deduplicates_by_record_id(self) -> None:
        axiell_item = api.LibraryWishlistItem(
            key="rec-1",
            record_id="rec-1",
            title="Dr. Stone 1",
            author=None,
            media_type="Buch",
            detail_url=None,
            available=True,
            availability_text="verfügbar",
            source="axiell",
        )
        local_dup = api.LibraryWishlistItem(
            key="rec-1",
            record_id="rec-1",
            title="Dr. Stone 1",
            author=None,
            media_type="Buch",
            detail_url=None,
            available=None,
            availability_text=None,
            source="local",
        )
        local_new = api.LibraryWishlistItem(
            key="rec-2",
            record_id="rec-2",
            title="Mein*Star 17",
            author=None,
            media_type="Buch",
            detail_url=None,
            available=None,
            availability_text=None,
            source="local",
        )
        merged = self.client._merge_wishlists([axiell_item], [local_dup, local_new])
        self.assertEqual([item.key for item in merged], ["rec-1", "rec-2"])
        self.assertEqual(merged[0].source, "axiell")

    def test_remove_axiell_wishlist_via_checkbox_and_wicket_submit_toolbar(self) -> None:
        wishlist_page = BeautifulSoup(
            """
            <div class="portlet-boundary_mediaList_WAR_arenaportlet_">
              <form id="mlForm" action="/protected/my-account/media-lists?submit=1">
                <input type="hidden" name="hf_0" value=""/>
                <div class="arena-item-toolbar">
                  <a class="mediaListLink-toolbar-remove"
                     onclick="wicketSubmitFormById('mlForm', '/protected/my-account/media-lists?wicket:remove', 'toolbar:removeLink');">
                    Entfernen
                  </a>
                </div>
                <div class="arena-library-record">
                  <span class="arena-select-item">
                    <input type="checkbox" name="items:1:check" value="on"/>
                  </span>
                  <span class="arena-record-id">14b670f7-5d6c-4682-b0d7-c4b5b909dafb</span>
                  <div class="arena-record-title"><span>Flight Simulator : Xbox Series X</span></div>
                </div>
              </form>
            </div>
            """,
            "html.parser",
        )
        posted: list[tuple[str, dict[str, str]]] = []

        async def fake_ensure_logged_in():
            return BeautifulSoup("<div></div>", "html.parser")

        async def fake_find_page(_overview):
            return wishlist_page

        async def fake_post_wicket(url: str, data: dict[str, str]) -> str:
            posted.append((url, data))
            return "<ajax-response></ajax-response>"

        self.client._async_ensure_logged_in = fake_ensure_logged_in
        self.client._async_find_wishlist_page = fake_find_page
        self.client._async_post_wicket_ajax = fake_post_wicket

        removed = asyncio.run(
            self.client.async_remove_from_axiell_wishlist(
                record_id="14b670f7-5d6c-4682-b0d7-c4b5b909dafb",
                title="Flight Simulator : Xbox Series X",
            )
        )

        self.assertTrue(removed)
        self.assertEqual(len(posted), 1)
        self.assertIn("wicket:remove", posted[0][0])
        self.assertEqual(posted[0][1].get("items:1:check"), "on")
        self.assertEqual(posted[0][1].get("toolbar:removeLink"), "1")

    def test_remove_axiell_wishlist_via_direct_arena_delete_link(self) -> None:
        wishlist_page = BeautifulSoup(
            """
            <div class="arena-library-record">
              <span class="arena-record-id">rec-del-1</span>
              <div class="arena-record-title"><span>Dr. Stone 1</span></div>
              <a class="arena-delete" title="Löschen"
                 onclick="wicketAjaxGet('/protected/my-account/media-lists?wicket:del=1')">Löschen</a>
            </div>
            """,
            "html.parser",
        )
        called: list[str] = []

        async def fake_ensure_logged_in():
            return BeautifulSoup("<div></div>", "html.parser")

        async def fake_find_page(_overview):
            return wishlist_page

        async def fake_get_wicket(url: str) -> str:
            called.append(url)
            return "<ajax-response></ajax-response>"

        self.client._async_ensure_logged_in = fake_ensure_logged_in
        self.client._async_find_wishlist_page = fake_find_page
        self.client._async_get_wicket_ajax = fake_get_wicket

        removed = asyncio.run(
            self.client.async_remove_from_axiell_wishlist(
                record_id="rec-del-1", title="Dr. Stone 1"
            )
        )

        self.assertTrue(removed)
        self.assertEqual(len(called), 1)
        self.assertIn("wicket:del=1", called[0])


if __name__ == "__main__":
    unittest.main()
