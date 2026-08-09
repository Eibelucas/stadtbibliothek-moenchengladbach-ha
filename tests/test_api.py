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


if __name__ == "__main__":
    unittest.main()
