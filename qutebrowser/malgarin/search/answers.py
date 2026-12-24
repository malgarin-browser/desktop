# SPDX-License-Identifier: GPL-3.0-or-later

"""Small, local answer grammar. Never execute input or cache user queries."""
from datetime import datetime
from decimal import Decimal, DecimalException, Subnormal, localcontext
from functools import cache
from pathlib import Path
import re
from typing import NamedTuple
from zoneinfo import TZPATH, ZoneInfo, ZoneInfoNotFoundError


class Answer(NamedTuple):
    text: str = ''
    color: str = ''
    zone: ZoneInfo | None = None
    kind = 'answer'
    detail = 'Enter to copy answer'

    @property
    def title(self):
        if self.zone is not None:
            return datetime.now(self.zone).strftime('%H:%M %Z')
        return self.text

    @property
    def clipboard(self):
        # Keep CSS commas, but make numbers pasteable back into the calculator.
        return self.title if self.color else self.title.replace(',', '')


_NUMBER = r'(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)'
_PERCENT = re.compile(rf'([+-]?{_NUMBER}) *% *of +([+-]?{_NUMBER})')
_CONVERT = re.compile(rf'([+-]?{_NUMBER}) *(°?[a-z]+) +(?:to|in) +(°?[a-z]+)')
_TOKEN = re.compile(rf'{_NUMBER}|sqrt|\*\*|[^ ]')
_PRECEDENCE = {'+': 1, '-': 1, '*': 2, '/': 2, '^': 4, '**': 4}
_COLOR = re.compile(r'#[0-9a-f]{3}(?:[0-9a-f]{3})?')
_DATE = re.compile(r'(?:[0-9]{4}([/-])[0-9]{1,2}\1[0-9]{1,2}|[0-9]{1,2}([/-])[0-9]{1,2}\2[0-9]{4})')
_OPERATION = re.compile(r'sqrt|[0-9)] *[+*/^-]')


def _calculate(text):
    # The catch-all token makes invalid characters fail, not disappear. Parse
    # decimal literals directly, without passing through Python floats or code.
    tokens = iter(_TOKEN.findall(text))
    token = next(tokens, None)
    operated = False

    def expression(minimum=1):
        nonlocal token, operated
        first, token = token, next(tokens, None)
        if first in ('+', '-'):
            value = expression(3)
            if first == '-':
                value = -value
        elif first in ('(', 'sqrt'):
            if first == 'sqrt':
                if token != '(':
                    raise ValueError
                token = next(tokens, None)
            value = expression()
            if token != ')':
                raise ValueError
            token = next(tokens, None)
            if first == 'sqrt':
                operated = True
                value = value.sqrt()
        elif first and first[0] in '0123456789.':
            value = Decimal(first)
        else:
            raise ValueError
        if value and not -24 <= value.adjusted() < 24:
            raise ValueError
        while (priority := _PRECEDENCE.get(token, 0)) >= minimum:
            operated = True
            op, token = token, next(tokens, None)
            # Powers associate right and bind more tightly than unary minus.
            right = expression(priority if op in ('^', '**') else priority + 1)
            if op == '+':
                value += right
            elif op == '-':
                value -= right
            elif op == '*':
                value *= right
            elif op == '/':
                value /= right
            else:
                if abs(right) > 64 or right != right.to_integral_value():
                    raise ValueError
                value **= right
        return value

    result = expression()
    if operated and token is None:
        return result
    return None


def _format(value, places=12):
    # Keep small nonzero conversions useful, e.g. millimetres to kilometres.
    if not value:
        return '0'
    if not value.is_finite() or not -24 <= value.adjusted() < 24:
        raise ValueError
    rounded = round(value, max(places, 3 - value.adjusted()))
    if not rounded:
        return '0'
    return format(rounded, ',f').rstrip('0').rstrip('.')


# Factors are exact in metres, grams, litres and seconds respectively.
_UNITS = {alias: (dimension, Decimal(factor))
          for dimension, factor, names in (
              ('length', '0.001', 'mm millimeter millimeters millimetre millimetres'),
              ('length', '0.01', 'cm centimeter centimeters centimetre centimetres'),
              ('length', '1', 'm meter meters metre metres'),
              ('length', '1000', 'km kilometer kilometers kilometre kilometres'),
              ('length', '0.0254', 'in inch inches'), ('length', '0.3048', 'ft foot feet'),
              ('length', '0.9144', 'yd yard yards'), ('length', '1609.344', 'mi mile miles'),
              ('mass', '0.001', 'mg milligram milligrams'), ('mass', '1', 'g gram grams'),
              ('mass', '1000', 'kg kilogram kilograms'), ('mass', '453.59237', 'lb lbs pound pounds'),
              ('mass', '28.349523125', 'oz ounce ounces'),
              ('volume', '0.001', 'ml milliliter milliliters millilitre millilitres'),
              ('volume', '1', 'l liter liters litre litres'),
              ('time', '1', 's sec second seconds'), ('time', '60', 'min minute minutes'),
              ('time', '3600', 'h hr hour hours'), ('time', '86400', 'd day days'),
          ) for alias in names.split()}
_TEMPS = {'°c': '°C', 'c': '°C', 'celsius': '°C', '°f': '°F', 'f': '°F', 'fahrenheit': '°F',
          'k': 'K', 'kelvin': 'K'}
_FREEZING = Decimal('273.15')


def _convert(value, source, target):
    if source in _TEMPS and target in _TEMPS:
        source, target = _TEMPS[source], _TEMPS[target]
        if source == '°F':
            value = (value - 32) * 5 / 9
        elif source == 'K':
            value -= _FREEZING
        if value < -_FREEZING:
            return None
        if target == '°F':
            value = value * 9 / 5 + 32
        elif target == 'K':
            value += _FREEZING
        return Answer(_format(value, 3) + (' K' if target == 'K' else target))
    if source not in _UNITS or target not in _UNITS:
        return None
    dimension, scale = _UNITS[source]
    other, divisor = _UNITS[target]
    if dimension == other:
        return Answer(f'{_format(value * scale / divisor, 3)} {target}')
    return None


@cache
def _cities():
    # Linux zone.tab includes city aliases (e.g. Addis Ababa) omitted by
    # zone1970.tab. Only read this small index on the first clock request.
    cities = {'utc': 'UTC', 'gmt': 'GMT'}
    for root in TZPATH:
        table = Path(root) / 'zone.tab'
        if table.is_file():
            for line in table.read_text(encoding='utf-8').splitlines():
                if line and not line.startswith('#'):
                    zone = line.split('\t')[2]
                    key = zone.lower().replace('_', ' ')
                    cities[key] = cities[key.rsplit('/', 1)[1]] = zone
            break
    return cities


def resolve(query):
    if not 3 <= len(query) <= 96 or query[0] not in '#0123456789+-.(sStT−':
        return None
    text = query.lower()
    if text.startswith('#'):
        if not _COLOR.fullmatch(text):
            return None
        rgb = text[1:] if len(text) == 7 else ''.join(c * 2 for c in text[1:])
        r, g, b = bytes.fromhex(rgb)
        return Answer(f'rgb({r}, {g}, {b})', color='#' + rgb)
    if text.startswith('time in '):
        city = ' '.join(text[8:].replace('_', ' ').split())
        if zone := _cities().get(city):
            try:
                return Answer(zone=ZoneInfo(zone))
            except ZoneInfoNotFoundError:
                return None
        return None
    if text[0] in 'st' and not text.startswith('sqrt'):
        return None
    text = text.replace('−', '-').replace('×', '*').replace('÷', '/')
    if _DATE.fullmatch(text):
        return None
    try:
        with localcontext() as context:
            # Keyword overrides to localcontext are only available on 3.11+.
            context.prec, context.Emax, context.Emin = 40, 48, -48
            context.traps[Subnormal] = True
            if match := _CONVERT.fullmatch(text):
                return _convert(Decimal(match[1]), match[2], match[3])
            if match := _PERCENT.fullmatch(text):
                value = Decimal(match[1]) * Decimal(match[2]) / 100
            elif _OPERATION.search(text):
                value = _calculate(text)
            else:
                return None
            if value is not None:
                return Answer(_format(value))
    except (DecimalException, ValueError):
        # Incomplete, invalid and out-of-range input remains a normal search.
        return None
    return None
