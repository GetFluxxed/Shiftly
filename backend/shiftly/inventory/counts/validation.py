"""Exact, bounded count measurements. A missing observation is not zero."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
import re

from ..validation import invalid
from ..quantities import decimal_text

MAX_QUANTITY = Decimal('999999999999999.999999999')
MAX_MASS_KG = Decimal('999999999999999999999999.999999999')
NINE_PLACES = Decimal('0.000000001')


def business_date(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        invalid('Choose the count date as YYYY-MM-DD.')
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        invalid('Choose a valid count date.')


def number(value, label, places=6):
    if not isinstance(value, str) or not re.fullmatch(rf'\d{{1,9}}(?:\.\d{{1,{places}}})?', value):
        invalid(f'{label} must be a nonnegative number with up to {places} decimal places.')
    return Decimal(value)


def mass_or_items(value, unit, base, weight=None):
    if unit == base:
        if base == 'each' and weight is None and value != value.to_integral_value():
            invalid('Individual items must be whole numbers.')
        return value
    if {unit, base} == {'g', 'kg'}:
        return value / 1000 if unit == 'g' else value * 1000
    if base == 'each' and unit in ('g','kg') and weight is not None:
        kilograms = mass_kg(value,unit)
        with localcontext() as context:
            context.prec = 50
            converted = (kilograms / weight).quantize(NINE_PLACES,rounding=ROUND_HALF_UP)
        if kilograms != 0 and converted == 0:
            invalid('This weight is too small to represent as an item quantity.')
        return converted
    invalid('Choose the product unit, or grams/kilograms for a weight.')


def mass_kg(value, unit):
    kilograms = value / 1000 if unit == 'g' else value
    rounded = kilograms.quantize(NINE_PLACES,rounding=ROUND_HALF_UP)
    if value != 0 and rounded == 0:
        invalid('This weight is too small to preserve in kilograms.')
    return rounded


def atomic_measurement(value, product):
    if not isinstance(value, dict):
        invalid('Enter a count or confirm none remaining.')
    mode, base = value.get('mode'), product['base_unit']
    weight = product.get('weight_per_each_kg')
    quantity_kg = None
    if mode == 'total' and set(value) == {'mode', 'amount', 'unit'}:
        entered = number(value['amount'], 'Total',9 if base=='each' and weight is not None else 6)
        quantity = mass_or_items(entered, value['unit'], base, weight)
        if base == 'each' and value['unit'] in ('g','kg'):
            quantity_kg = mass_kg(entered,value['unit'])
        entry = {'mode': mode, 'amount': decimal_text(entered), 'unit': value['unit']}
    elif mode == 'containers' and set(value) == {'mode', 'fullContainers', 'partialAmount', 'partialUnit'}:
        full = value['fullContainers']
        if type(full) is not int or not 0 <= full <= 1_000_000:
            invalid('Full containers must be a whole number between zero and one million.')
        if product['container_amount'] is None:
            invalid('This product has no full-container reference. Enter its measured total instead.')
        partial = number(value['partialAmount'], 'Net partial amount',9 if base=='each' and weight is not None else 6)
        quantity = full * product['container_amount'] + mass_or_items(partial, value['partialUnit'], base, weight)
        if base == 'each' and value['partialUnit'] in ('g','kg'):
            with localcontext() as context:
                context.prec = 50
                quantity_kg = (full * product['container_amount'] * weight + mass_kg(partial,value['partialUnit'])).quantize(NINE_PLACES,rounding=ROUND_HALF_UP)
        entry = {'mode': mode, 'fullContainers': full, 'partialAmount': decimal_text(partial), 'partialUnit': value['partialUnit']}
    elif mode == 'packages' and set(value) == {'mode', 'packages', 'partialAmount', 'partialUnit'}:
        selections = value['packages']
        if not isinstance(selections, list) or len(selections) > 40:
            invalid('Choose at most 40 package options for this location.')
        options = {option['id']: option for option in product.get('packages', []) if option['active']}
        seen, normalized = set(), []
        partial = number(value['partialAmount'], 'Net partial amount',9 if base=='each' and weight is not None else 6)
        with localcontext() as context:
            context.prec = 50
            quantity = mass_or_items(partial, value['partialUnit'], base, weight)
            for selection in selections:
                if not isinstance(selection, dict) or set(selection) != {'packageId', 'count'}:
                    invalid('Each package entry needs its package and full quantity.')
                package_id, count = selection['packageId'], selection['count']
                if not isinstance(package_id, str) or package_id not in options or package_id in seen:
                    invalid('Choose each package once from this count’s saved options.')
                if type(count) is not int or not 0 <= count <= 1_000_000:
                    invalid('Full packages must be a whole number between zero and one million.')
                seen.add(package_id)
                quantity += Decimal(options[package_id]['amount']) * count
                normalized.append({'packageId': package_id, 'count': count})
        entry = {'mode': mode, 'packages': sorted(normalized, key=lambda item: item['packageId']),
                 'partialAmount': decimal_text(partial), 'partialUnit': value['partialUnit']}
        if base == 'each' and value['partialUnit'] in ('g','kg'):
            with localcontext() as context:
                context.prec = 50
                package_items = sum(Decimal(options[item['packageId']]['amount']) * item['count'] for item in normalized)
                quantity_kg = (package_items * weight + mass_kg(partial,value['partialUnit'])).quantize(NINE_PLACES,rounding=ROUND_HALF_UP)
    else:
        invalid('Choose a measured total, full containers or package quantities plus a net partial amount.')
    if quantity > MAX_QUANTITY:
        invalid('The counted quantity is too large.')
    if base == 'each' and weight is not None:
        with localcontext() as context:
            context.prec = 50
            projected_mass = quantity_kg if quantity_kg is not None else (
                quantity * weight).quantize(NINE_PLACES,rounding=ROUND_HALF_UP)
        if projected_mass > MAX_MASS_KG:
            invalid('The counted weight is too large.')
    if base == 'each' and weight is None and quantity != quantity.to_integral_value():
        invalid('Individual items must be whole numbers unless an item weight is configured.')
    return quantity, entry, quantity_kg


def measurement(value, product):
    if isinstance(value,dict) and value.get('mode') == 'amounts':
        if set(value) != {'mode','amounts'} or not isinstance(value['amounts'],list) or not 1 <= len(value['amounts']) <= 9:
            invalid('Enter one to nine count amounts for this location.')
        components = []
        base, weight = product['base_unit'],product.get('weight_per_each_kg')
        with localcontext() as context:
            context.prec = 50
            quantity = Decimal(0)
            quantity_kg = Decimal(0) if base=='each' and weight is not None else None
            for component in value['amounts']:
                component_quantity,normalized,component_kg = atomic_measurement(component,product)
                quantity += component_quantity
                if quantity_kg is not None:
                    quantity_kg += (component_kg if component_kg is not None else
                                    (component_quantity*weight).quantize(NINE_PLACES,rounding=ROUND_HALF_UP))
                components.append(normalized)
            if quantity_kg is not None:
                quantity_kg = quantity_kg.quantize(NINE_PLACES,rounding=ROUND_HALF_UP)
        if quantity > MAX_QUANTITY:
            invalid('The counted quantity is too large.')
        if quantity_kg is not None and quantity_kg > MAX_MASS_KG:
            invalid('The counted weight is too large.')
        return quantity,{'mode':'amounts','amounts':components},quantity_kg
    return atomic_measurement(value,product)


def bounded_total(quantity):
    if quantity > MAX_QUANTITY:
        invalid('The combined quantity across shelves is too large.')
