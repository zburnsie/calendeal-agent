from datetime import date, timedelta
from pathlib import Path

from calendeal import sources
from calendeal.matcher import hard_filter
from calendeal.models import UserProfile
from calendeal.sources import dealnews

FIXTURE = Path(__file__).parent / "fixtures" / "dealnews_sample.xml"


def _deals():
    return dealnews.parse_feed(FIXTURE.read_text(), category="clothing")


def test_parses_structured_fields():
    deals = _deals()
    assert len(deals) == 3  # empty item skipped
    hoodie = deals[0]
    assert hoodie.store == "Trailpeak" and hoodie.source == "dealnews" and hoodie.channel == "online"
    assert hoodie.category == "clothing" and hoodie.product_type == "sweatshirts & hoodies"
    assert hoodie.brand == "Trailpeak"            # title starts with the retailer = brand's own store
    assert hoodie.promo_code == "CYBER + EXTRA20"  # stacked codes kept together
    assert "<" not in hoodie.description and "Buy Now" not in hoodie.description


def test_real_end_date_in_local_time():
    hoodie = _deals()[0]
    # 11:59 PM Eastern on Dec 1 is still Dec 1 in Utah
    assert hoodie.start == date(2026, 12, 1) and hoodie.end == date(2026, 12, 1)


def test_ninety_day_placeholder_means_unknown():
    shoes = _deals()[1]
    assert shoes.end == shoes.start + timedelta(days=dealnews.DEFAULT_DAYS)
    assert shoes.brand == ""                     # sold by a different store than the brand
    assert shoes.promo_code == ""


def test_early_morning_expiry_counts_as_previous_day():
    sale = _deals()[2]
    assert sale.end == date(2026, 12, 2)          # "ends 3 AM Dec 3" -> last day Dec 2
    assert sale.product_type == ""                # generic category isn't a product type
    assert sale.promo_code == "BIGSALE"           # curly opening quote handled


def test_registered_and_filterable():
    assert sources.SOURCES["dealnews"] is dealnews
    expired = UserProfile(name="t", categories=["clothing"])
    # On Dec 2 the hoodie (ended Dec 1) is dropped by the normal expiry filter
    left = hard_filter(_deals(), expired, today=date(2026, 12, 2))
    assert all(d.title != _deals()[0].title for d in left)
