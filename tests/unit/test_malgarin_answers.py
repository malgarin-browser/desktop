# SPDX-License-Identifier: GPL-3.0-or-later

"""Local answers must work without a QApplication, profile or network."""

import pytest

from qutebrowser.malgarin.search import answers


@pytest.mark.parametrize('query, expected', [
    ('125 * 48', '6,000'), ('15% of 2500', '375'), ('10 km to miles', '6.214 miles'),
    ('32 c to f', '89.6°F'), ('sqrt(144)', '12'), ('0.1+0.2', '0.3'),
    ('-(3+4) * 2', '-14'), ('2^3^2', '512'), ('-2^2', '-4'), ('6/2+7', '10'),
    ('2 × 3 ÷ 4', '1.5'), ('-40°F to °C', '-40°C'), ('0 k to c', '-273.15°C'),
    ('1 mm in km', '0.000001 km'), ('1 lb to g', '453.592 g'), ('2 h to min', '120 min'),
])
def test_calculation(query, expected):
    result = answers.resolve(query)
    assert result.title == expected
    assert result.clipboard == expected.replace(',', '')


@pytest.mark.parametrize('query', [
    '1/0', '1 +', '1..2+5', '2 3+4', 'sqrt(-1)', 'sqrt(9) trailing', '2^999999', '2^2^99',
    '1' * 96 + '+1', '3 m to kg', '-1 k to c', 'time in unknown city', '#notrgb',
    '2026-01-03', '2026', '1+2;quit', 'sqrt(4).__class__', 'ordinary search', '127.0.0.1',
])
def test_fall_back_to_search(query):
    assert answers.resolve(query) is None


def test_color_and_city():
    answer = answers.resolve('#aBc')
    assert answer.color == '#aabbcc'
    assert answer.clipboard == 'rgb(170, 187, 204)'
    assert answers.resolve('Time in Addis Ababa').zone.key == 'Africa/Addis_Ababa'
