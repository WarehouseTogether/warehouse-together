from decimal import Decimal

import pytest

from Web.scripts.apply_test_warehouse_layout import make_plan, swap_code


def test_swaps_bay_and_position_without_changing_aisle_or_level():
    assert swap_code('A01B04') == 'A04B01'
    assert swap_code('C02E06') == 'C06E02'


def test_layout_preserves_bay_pitch_and_clear_aisle_and_flue_gaps():
    rows = [{'id': code} for code in ['A01A01', 'A03A01', 'A01B02', 'B01A01', 'C01A01', 'D01A01', 'INB']]
    plan = {p['new']: p for p in make_plan(rows)}
    assert plan['A02B01']['x'] == Decimal('3.6')
    assert plan['A02B01']['z'] == Decimal('1.8')
    assert plan['A01A03']['x'] == Decimal('2.4')
    assert plan['B01A01']['y'] - plan['A01A01']['y'] - 1 == Decimal('2.7')
    assert plan['C01A01']['y'] - plan['B01A01']['y'] - 1 == Decimal('0.2')
    assert plan['D01A01']['y'] - plan['C01A01']['y'] - 1 == Decimal('2.7')
    assert plan['A02B01']['height'] == Decimal('1.6')
    assert 'INB' not in plan


def test_second_application_is_rejected_to_avoid_swapping_ids_back():
    with pytest.raises(ValueError, match='already exists'):
        make_plan([{'id': 'A04B01', 'x': 0}])


@pytest.mark.parametrize('code', ['A00B04', 'A01B00', 'SHIP01'])
def test_invalid_rack_codes_are_rejected(code):
    with pytest.raises(ValueError):
        swap_code(code)


def test_extended_layout_has_complete_aisles_bays_levels_and_positions():
    from Web.scripts.extend_test_warehouse_layout import desired_locations

    rows = desired_locations()
    by_id = {row['id']: row for row in rows}
    assert len(rows) == len(by_id) == 1200
    assert sum(row['location_type_id'] == 'PICK' for row in rows) == 240
    assert sum(row['location_type_id'] == 'BULK' for row in rows) == 960
    assert by_id['J08E03']['x'] == Decimal('27.6')
    assert by_id['J08E03']['y'] == Decimal('23.3')
    assert by_id['J08E03']['z'] == Decimal('7.2')
    assert by_id['A08B03']['zone_id'] == 'A_BULK'
