import { describe, expect, it } from 'vitest';
import { ruleReason } from '../test/declarations';
import {
  areasOf,
  earlierVersions,
  expectationKey,
  featureKey,
  marksOf,
  outOf100,
  pointsToCheck,
  ruleReferred,
  valueText,
  type Reason,
} from './reasons';

const signal: Reason = {
  kind: 'signal',
  signal: 'dev-valuation.score',
  plugin_id: 'dev-valuation',
  score: 0.82,
  key: 'signal:dev-valuation.score',
  from_version: 1,
};
const standing: Reason = { kind: 'standing', since_version: 1, key: 'standing:1', from_version: 2 };

describe('the points to check', () => {
  it('number rule and signal reasons in order, and say a standing without numbering it', () => {
    const { points, standsSince } = pointsToCheck([ruleReason(), signal, standing]);

    expect(points.map((point) => [point.number, point.reason.kind])).toEqual([
      [1, 'rule'],
      [2, 'signal'],
    ]);
    expect(standsSince).toBe(1);
  });

  it('are none when the decision gives no reason', () => {
    expect(pointsToCheck([])).toEqual({ points: [], standsSince: null });
  });
});

describe('the marks on the declaration', () => {
  it('put each rule point on the parts of the form its conditions looked at', () => {
    const newImporter = ruleReason({
      triggers: [
        { field: 'importer.age_months', op: 'less_than', expected: 6, actual: 3 },
        { field: 'hs.chapter', op: 'equals', expected: '87', actual: '87' },
      ],
    });
    const { points } = pointsToCheck([ruleReason(), signal, newImporter]);

    const marks = marksOf(points, 1);

    expect(marks.get('mainLineHs')).toEqual([1, 3]);
    expect(marks.get('importer')).toEqual([3]);
    expect([...marks.keys()].sort()).toEqual(['importer', 'mainLineHs']);
  });

  it('mark only the points of the version shown, and say which earlier versions the others are from', () => {
    const fromFirst = ruleReason({ from_version: 1 });
    const fromSecond = ruleReason({ rule_id: 'R-2', key: 'rule:R-2@1', from_version: 2 });
    const { points } = pointsToCheck([fromFirst, fromSecond]);

    expect(marksOf(points, 2).get('mainLineHs')).toEqual([2]);
    expect(earlierVersions(points, 2)).toEqual([1]);
    expect(earlierVersions(points, 1)).toEqual([]);
  });

  it('leave a feature the console does not know unmarked', () => {
    expect(areasOf('plugin.something')).toEqual([]);
  });
});

describe('the plain words of a condition', () => {
  it('name known features and comparisons from the catalogue', () => {
    expect(featureKey('importer.age_months')).toBe('feature.importer.age_months');
    expect(featureKey('unknown.feature')).toBeNull();
    expect(expectationKey('less_than')).toBe('looksFor.less_than');
    expect(expectationKey('sounds_like')).toBeNull();
  });

  it('write numbers in the reader language and lists joined', () => {
    expect(valueText(1.4509, 'en')).toBe('1.45');
    expect(valueText(1234.5, 'fr')).toBe('1 234,5');
    expect(valueText(['CN', 'VN'], 'en')).toBe('CN, VN');
    expect(valueText('64', 'en')).toBe('64');
  });

  it('give a score out of 100', () => {
    expect(outOf100(0.82)).toBe(82);
    expect(outOf100(0.999)).toBe(100);
  });
});

describe('a condition on another rule', () => {
  it('names the rule it refers to, and nothing else', () => {
    expect(ruleReferred({ field: 'rule:R-BASE', op: 'fired', expected: true, actual: 'true' })).toBe('R-BASE');
    expect(ruleReferred({ field: 'rule:R-TRUSTED', op: 'not_fired', expected: true, actual: 'false' })).toBe('R-TRUSTED');
    expect(ruleReferred({ field: 'hs.code', op: 'starts_with', expected: '87', actual: '8703' })).toBeNull();
  });
});
