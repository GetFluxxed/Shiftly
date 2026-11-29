import assert from 'node:assert/strict';
import test from 'node:test';
import { canonicalItemWeightKg, shiftDecimal } from '../src/inventory/itemWeight';

test('item weight decimal shifts preserve the original decimal position', () => {
  assert.equal(shiftDecimal('0.1', 3), '100');
  assert.equal(shiftDecimal('0.5', -3), '0.0005');
  assert.equal(shiftDecimal('0.001', 3), '1');
  assert.equal(shiftDecimal('0000.1000', 3), '100');
  assert.equal(shiftDecimal('100', -3), '0.1');
  assert.equal(shiftDecimal(shiftDecimal('0.123456789', 3)!, -3), '0.123456789');
});

test('canonical item weights validate the converted kilogram value', () => {
  assert.equal(canonicalItemWeightKg('0.5', 'g'), '0.0005');
  assert.equal(canonicalItemWeightKg('999999999999', 'g'), '999999999.999');
  assert.equal(canonicalItemWeightKg('1000000000000', 'g'), null);
  assert.equal(canonicalItemWeightKg('0', 'kg'), null);
  assert.equal(canonicalItemWeightKg('1.1234567890', 'kg'), null);
  assert.equal(canonicalItemWeightKg('.', 'g'), null);
});
