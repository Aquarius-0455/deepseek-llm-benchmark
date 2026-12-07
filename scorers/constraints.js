const {
  buildResult,
  getExpected,
  normalizeText,
} = require('./common');

module.exports = (output, context) => {
  const expected = getExpected(context);
  const constraints = expected.constraints || [];
  const text = String(output ?? '');
  const normalized = normalizeText(text);
  const errors = [];

  for (const rule of constraints) {
    if (rule.kind === 'maxCharacters') {
      const count = [...text.replace(/\s/gu, '')].length;
      if (count > rule.value) {
        errors.push(`字符数 ${count} 超过上限 ${rule.value}`);
      }
    } else if (rule.kind === 'minCharacters') {
      const count = [...text.replace(/\s/gu, '')].length;
      if (count < rule.value) {
        errors.push(`字符数 ${count} 低于下限 ${rule.value}`);
      }
    } else if (rule.kind === 'requiredPhrase') {
      if (!normalized.includes(normalizeText(rule.value))) {
        errors.push(`缺少必需短语“${rule.value}”`);
      }
    } else if (rule.kind === 'forbiddenPhrase') {
      if (normalized.includes(normalizeText(rule.value))) {
        errors.push(`出现禁止短语“${rule.value}”`);
      }
    } else if (rule.kind === 'mustEndWith') {
      if (!text.trim().endsWith(rule.value)) {
        errors.push(`结尾必须为“${rule.value}”`);
      }
    } else {
      errors.push(`未知约束类型：${rule.kind}`);
    }
  }

  return buildResult(
    errors.length === 0,
    errors.length === 0 ? 1 : 0,
    errors.length === 0 ? '附加约束检查通过' : errors.join('；'),
    { constraints: errors.length === 0 ? 1 : 0 },
  );
};
