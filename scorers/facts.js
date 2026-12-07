const {
  asGroups,
  buildResult,
  getExpected,
  matchingGroup,
  normalizeText,
} = require('./common');

module.exports = (output, context) => {
  const expected = getExpected(context);
  const normalizedOutput = normalizeText(output);
  const requiredGroups = asGroups(expected.requiredFacts);
  const forbiddenGroups = asGroups(expected.forbiddenFacts);

  const missing = requiredGroups
    .filter((group) => !matchingGroup(normalizedOutput, group))
    .map((group) => group.join(' / '));

  const forbiddenHits = forbiddenGroups
    .map((group) => matchingGroup(normalizedOutput, group))
    .filter(Boolean);

  const requiredTotal = requiredGroups.length;
  const requiredFound = requiredTotal - missing.length;
  const requiredScore =
    requiredTotal === 0 ? 1 : requiredFound / requiredTotal;
  const forbiddenScore = forbiddenHits.length === 0 ? 1 : 0;
  const score = requiredScore * forbiddenScore;
  const pass = missing.length === 0 && forbiddenHits.length === 0;

  const details = [];
  if (missing.length > 0) {
    details.push(`缺少关键事实：${missing.join('；')}`);
  }
  if (forbiddenHits.length > 0) {
    details.push(`出现禁止事实：${forbiddenHits.join('；')}`);
  }

  return buildResult(
    pass,
    score,
    details.length > 0 ? details.join('。') : '关键事实检查通过',
    {
      requiredFacts: requiredScore,
      forbiddenFacts: forbiddenScore,
    },
  );
};
