"""Realistic offline demo data for Stadtbibliothek Mönchengladbach."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from .api import (
    LibraryAccount,
    LibraryCatalogItem,
    LibraryFee,
    LibraryHistoryItem,
    LibraryHolding,
    LibraryLoan,
    LibraryReservation,
    LibrarySearchResult,
    LibraryWatchlistMatch,
    LibraryWishlistItem,
)


def build_demo_account(today: date) -> LibraryAccount:
    """Create a rich, realistic demo account for testing without portal access."""
    return LibraryAccount(
        loans=(
            LibraryLoan(
                key="demo-loan-1",
                record_id="demo-rec-drstone3",
                title="Dr. Stone. 3., Zwei Millionen Jahre",
                author="Inagaki, Riichirō",
                media_type="Buch",
                year="2019",
                loan_date=today - timedelta(days=27),
                due_date=today + timedelta(days=1),
                renewable=True,
            ),
            LibraryLoan(
                key="demo-loan-2",
                record_id="demo-rec-zelda",
                title="The Legend of Zelda: Tears of the Kingdom (Switch)",
                author="Nintendo",
                media_type="Switch-Spiel",
                year="2023",
                loan_date=today - timedelta(days=16),
                due_date=today - timedelta(days=2),
                renewable=False,
            ),
            LibraryLoan(
                key="demo-loan-3",
                record_id="demo-rec-cleancode",
                title="Clean Code – Refactoring, Patterns, Testen und Techniken",
                author="Martin, Robert C.",
                media_type="Buch",
                year="2021",
                loan_date=today - timedelta(days=14),
                due_date=today + timedelta(days=14),
                renewable=True,
            ),
        ),
        fees=Decimal("2.50"),
        fee_items=(
            LibraryFee(
                description="Versäumnisgebühr (Switch-Spiel)",
                amount=Decimal("1.50"),
                fee_date=today - timedelta(days=1),
            ),
            LibraryFee(
                description="Vormerkgebühr",
                amount=Decimal("1.00"),
                fee_date=today - timedelta(days=5),
            ),
        ),
        reservations=(
            LibraryReservation(
                key="demo-res-1",
                record_id="demo-rec-meinstar17",
                title="Mein*Star. 17.",
                author="Akasaka, Aka",
                media_type="Buch",
                year="2026",
                created_date=today - timedelta(days=10),
                expiry_date=today + timedelta(days=60),
                pickup_date=today + timedelta(days=5),
                pickup_library="Zentralbibliothek Carl Brandts Haus",
                queue_number="1",
            ),
            LibraryReservation(
                key="demo-res-2",
                record_id="demo-rec-cyberpunk",
                title="Cyberpunk 2077: Ultimate Edition : PS5",
                author="CD Projekt Red",
                media_type="Playstation-Spiel",
                year="2024",
                created_date=today - timedelta(days=3),
                expiry_date=today + timedelta(days=90),
                pickup_date=None,
                pickup_library="Zentralbibliothek Carl Brandts Haus",
                queue_number="2",
            ),
        ),
        history=(
            LibraryHistoryItem(
                title="Dr. Stone. 1., Stone World",
                author="Inagaki, Riichirō",
                loan_date=today - timedelta(days=55),
                return_date=today - timedelta(days=30),
            ),
            LibraryHistoryItem(
                title="Dr. Stone. 2., Zwei Reiche der Stone World",
                author="Inagaki, Riichirō",
                loan_date=today - timedelta(days=55),
                return_date=today - timedelta(days=30),
            ),
        ),
        wishlist=(
            LibraryWishlistItem(
                key="demo-wish-1",
                record_id="9bdf8835-56c1-4668-b791-bfb2636aa14a",
                title="Sword Art Online - Lost Song : PS4",
                author="Bandai Namco",
                media_type="Playstation-Spiel",
                detail_url="https://moenchengladbach.arena.axiell.de/results?p_p_id=crDetailWicket_WAR_arenaportlet&p_p_lifecycle=1&p_p_state=normal&p_r_p_arena_urn%3Aarena_search_item_id=9bdf8835-56c1-4668-b791-bfb2636aa14a&p_r_p_arena_urn%3Aarena_agency_name=ADEMGLADBACH&p_r_p_arena_urn%3Aarena_search_item_no=0&p_r_p_arena_urn%3Aarena_arena_member_id=496566166",
                available=True,
                availability_text="Zentralbibliothek: ausleihbar (Games PS4 - 1. OG Regal 4)",
                holdings=(
                    LibraryHolding(
                        branch="Zentralbibliothek",
                        department="Zentralbibliothek",
                        shelf_mark="Games PS4 - 1. OG Regal 4",
                        status="ausleihbar",
                        available=True,
                        excluded=False,
                    ),
                ),
                source="local",
            ),
            LibraryWishlistItem(
                key="demo-wish-2",
                record_id="demo-rec-onepiece108",
                title="One Piece. 108.",
                author="Oda, Eiichirō",
                media_type="Buch",
                detail_url=None,
                available=False,
                availability_text=f"Zentralbibliothek: ausgeliehen (mangas One Pi - UG Regal 26) [bis {today + timedelta(days=9):%d.%m.%Y}]",
                holdings=(
                    LibraryHolding(
                        branch="Zentralbibliothek",
                        department="Zentralbibliothek",
                        shelf_mark="mangas One Pi - UG Regal 26",
                        status="ausgeliehen",
                        available=False,
                        due_date=today + timedelta(days=9),
                        excluded=False,
                    ),
                    LibraryHolding(
                        branch="Stadtteilbibliothek Rheydt",
                        department="Stadtteilbibliothek Rheydt",
                        shelf_mark="Jugend Mangas",
                        status="ausleihbar",
                        available=True,
                        excluded=True,
                    ),
                ),
                source="local",
            ),
        ),
        membership_expiry=today + timedelta(days=240),
        watchlist_matches=(
            LibraryWatchlistMatch(
                query="Dr. Stone",
                key="demo-watch-1",
                record_id="demo-rec-drstone27",
                title="Dr. Stone. 27. (Demo-Treffer)",
                author="Inagaki, Riichirō",
                media_type="Buch",
                year="2026",
                shelf_mark="mangas Dr. St - UG Regal 25",
            ),
        ),
    )


def build_demo_search_result(query: str, today: date) -> LibrarySearchResult:
    """Offline fallback catalog search hits when public catalog is unreachable."""
    cleaned = query.strip()
    catalog = (
        LibraryCatalogItem(
            record_id="demo-search-1",
            title=f"{cleaned} – Band 1 (Demo)",
            author="Beispiel, Autor:in",
            media_type="Buch",
            year="2025",
            edition="1. Aufl.",
            shelf_mark="mangas Demo - UG Regal 25",
            available=True,
            availability_text="Zentralbibliothek: ausleihbar (mangas Demo - UG Regal 25)",
            holdings=(
                LibraryHolding(
                    branch="Zentralbibliothek",
                    department="Zentralbibliothek",
                    shelf_mark="mangas Demo - UG Regal 25",
                    status="ausleihbar",
                    available=True,
                    excluded=False,
                ),
            ),
        ),
        LibraryCatalogItem(
            record_id="demo-search-2",
            title=f"{cleaned} – Special Edition : PS5 (Demo)",
            author="Demo Studio",
            media_type="Playstation-Spiel",
            year="2024",
            shelf_mark="Games PS5 - 1. OG Regal 4",
            available=False,
            availability_text=f"Zentralbibliothek: ausgeliehen (Games PS5 - 1. OG Regal 4) [bis {today + timedelta(days=6):%d.%m.%Y}]",
            holdings=(
                LibraryHolding(
                    branch="Zentralbibliothek",
                    department="Zentralbibliothek",
                    shelf_mark="Games PS5 - 1. OG Regal 4",
                    status="ausgeliehen",
                    available=False,
                    due_date=today + timedelta(days=6),
                    excluded=False,
                ),
                LibraryHolding(
                    branch="Stadtteilbibliothek Rheydt",
                    department="Stadtteilbibliothek Rheydt",
                    shelf_mark="Games Regal 1",
                    status="ausleihbar",
                    available=True,
                    excluded=True,
                ),
            ),
        ),
    )
    return LibrarySearchResult(query=cleaned, total_hits=len(catalog), items=catalog)
