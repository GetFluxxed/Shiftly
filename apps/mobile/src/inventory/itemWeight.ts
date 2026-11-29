export function shiftDecimal(value: string, places: number): string | null {
  if (!/^\d+(?:\.\d+)?$/.test(value)) return null;
  const [whole = '', fraction = ''] = value.split('.');
  const digits = `${whole}${fraction}`;
  const point = whole.length + places;
  const shifted = point <= 0 ? `0.${'0'.repeat(-point)}${digits}`
    : point >= digits.length ? `${digits}${'0'.repeat(point - digits.length)}`
      : `${digits.slice(0, point)}.${digits.slice(point)}`;
  const [shiftedWhole = '0', shiftedFraction = ''] = shifted.split('.');
  const normalizedWhole = shiftedWhole.replace(/^0+(?=\d)/, '') || '0';
  const normalizedFraction = shiftedFraction.replace(/0+$/, '');
  return normalizedFraction ? `${normalizedWhole}.${normalizedFraction}` : normalizedWhole;
}

export function canonicalItemWeightKg(value: string, unit: 'g' | 'kg'): string | null {
  const trimmed = value.trim();
  if (!(unit === 'g' ? /^\d{1,12}(?:\.\d{1,9})?$/ : /^\d{1,9}(?:\.\d{1,9})?$/).test(trimmed)) return null;
  const kg = unit === 'g' ? shiftDecimal(trimmed, -3) : shiftDecimal(trimmed, 0);
  if (!kg || !/^\d{1,9}(?:\.\d{1,9})?$/.test(kg) || !/[1-9]/.test(kg)) return null;
  return kg;
}
