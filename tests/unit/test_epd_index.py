from carbonmatch.epd.index import EPDIndex
from carbonmatch.epd.schema import EPDRecord


def _record(epd_id: str, tier_type: str, material_class: str, name: str) -> EPDRecord:
    return EPDRecord(
        epd_id=epd_id,
        name=name,
        material_class=material_class,
        tier_type=tier_type,
        pcr="EN 15804+A2",
        declared_unit="m3",
        modules=["A1", "A2", "A3"],
        gwp_total=100.0,
        valid_until="2030-01-01",
    )


def test_search_prioritizes_product_specific_epds_before_industry_average():
    industry = _record(
        "EPD-IND",
        "industry_average",
        "concrete_40mpa",
        "Concrete 40 MPa ready-mix regional average",
    )
    product = _record(
        "EPD-PROD",
        "product_specific",
        "concrete",
        "Concrete product",
    )

    results = EPDIndex([industry, product]).search("concrete_40mpa")

    assert [record.epd_id for record in results] == ["EPD-PROD", "EPD-IND"]
