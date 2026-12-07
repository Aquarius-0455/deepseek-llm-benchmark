const {
  buildResult,
  getExpected,
  normalizeText,
} = require('./common');

function stripCodeFence(output) {
  return output
    .trim()
    .replace(/^```(?:json|JSON)?\s*/u, '')
    .replace(/\s*```$/u, '')
    .trim();
}

function parseJsonOutput(output, format) {
  const trimmed = output.trim();
  const fenced = /^```/u.test(trimmed);
  if (fenced && !format.allowCodeFence) {
    return {
      value: null,
      reason: '输出使用了 Markdown 代码块',
    };
  }

  try {
    return {
      value: JSON.parse(stripCodeFence(trimmed)),
      reason: '',
    };
  } catch (error) {
    return {
      value: null,
      reason: `无法解析 JSON：${error.message}`,
    };
  }
}

function validateJson(value, format) {
  const errors = [];

  if (format.objectType === 'object') {
    if (!value || Array.isArray(value) || typeof value !== 'object') {
      errors.push('根节点必须是对象');
    }
  }

  if (format.objectType === 'array' && !Array.isArray(value)) {
    errors.push('根节点必须是数组');
  }

  if (
    Number.isInteger(format.arrayLength)
    && (!Array.isArray(value) || value.length !== format.arrayLength)
  ) {
    errors.push(`数组长度必须为 ${format.arrayLength}`);
  }

  for (const key of format.requiredKeys || []) {
    if (!value || !Object.prototype.hasOwnProperty.call(value, key)) {
      errors.push(`缺少字段 ${key}`);
    }
  }

  for (const [key, expectedValue] of Object.entries(
    format.requiredValues || {},
  )) {
    if (!value || JSON.stringify(value[key]) !== JSON.stringify(expectedValue)) {
      errors.push(
        `字段 ${key} 应为 ${JSON.stringify(expectedValue)}`,
      );
    }
  }

  for (const [key, length] of Object.entries(
    format.arrayFieldLengths || {},
  )) {
    if (!value || !Array.isArray(value[key]) || value[key].length !== length) {
      errors.push(`字段 ${key} 必须是长度为 ${length} 的数组`);
    }
  }

  for (const [key, type] of Object.entries(format.fieldTypes || {})) {
    const actual = Array.isArray(value?.[key])
      ? 'array'
      : value?.[key] === null
        ? 'null'
        : typeof value?.[key];
    if (actual !== type) {
      errors.push(`字段 ${key} 类型应为 ${type}，实际为 ${actual}`);
    }
  }

  if (format.objectType === 'array' && Array.isArray(value)) {
    const requiredItemKeys = format.itemRequiredKeys || [];
    const itemFieldTypes = format.itemFieldTypes || {};

    value.forEach((item, index) => {
      for (const key of requiredItemKeys) {
        if (
          !item
          || typeof item !== 'object'
          || !Object.prototype.hasOwnProperty.call(item, key)
        ) {
          errors.push(`第 ${index + 1} 项缺少字段 ${key}`);
        }
      }

      for (const [key, type] of Object.entries(itemFieldTypes)) {
        const actual = Array.isArray(item?.[key])
          ? 'array'
          : item?.[key] === null
            ? 'null'
            : typeof item?.[key];
        if (actual !== type) {
          errors.push(
            `第 ${index + 1} 项字段 ${key} 类型应为 ${type}，实际为 ${actual}`,
          );
        }
      }
    });
  }

  return errors;
}

function validateBullets(output, format) {
  const lines = output
    .split(/\r?\n/u)
    .map((line) => line.trim())
    .filter(Boolean);
  const bulletPattern = /^[-*]\s+\S+/u;
  const bullets = lines.filter((line) => bulletPattern.test(line));
  const errors = [];

  if (bullets.length !== format.count) {
    errors.push(`项目符号数量应为 ${format.count}，实际为 ${bullets.length}`);
  }
  if (lines.length !== bullets.length) {
    errors.push('除项目符号外不应输出其他非空文本');
  }

  for (const rule of format.linePatternCounts || []) {
    const regex = new RegExp(rule.pattern, 'u');
    const count = bullets.filter((line) => regex.test(line)).length;
    if (count !== rule.count) {
      errors.push(`匹配 ${rule.label || rule.pattern} 的行数应为 ${rule.count}`);
    }
  }

  return errors;
}

function countSentences(output) {
  const matches = output.match(/[^。！？!?]+[。！？!?]/gu);
  return matches ? matches.length : 0;
}

module.exports = (output, context) => {
  const expected = getExpected(context);
  const format = expected.format || { type: 'any' };
  const text = String(output ?? '');

  if (format.type === 'any' || !format.type) {
    return buildResult(true, 1, '无严格格式要求', { format: 1 });
  }

  if (format.type === 'exact') {
    const pass = normalizeText(text) === normalizeText(format.value);
    return buildResult(
      pass,
      pass ? 1 : 0,
      pass
        ? '严格文本匹配通过'
        : `期望“${format.value}”，实际为“${text.trim()}”`,
      { format: pass ? 1 : 0 },
    );
  }

  if (format.type === 'json') {
    const parsed = parseJsonOutput(text, format);
    if (parsed.value === null) {
      return buildResult(false, 0, parsed.reason, { format: 0 });
    }
    const errors = validateJson(parsed.value, format);
    return buildResult(
      errors.length === 0,
      errors.length === 0 ? 1 : 0,
      errors.length === 0 ? 'JSON 格式检查通过' : errors.join('；'),
      { format: errors.length === 0 ? 1 : 0 },
    );
  }

  if (format.type === 'bullets') {
    const errors = validateBullets(text, format);
    return buildResult(
      errors.length === 0,
      errors.length === 0 ? 1 : 0,
      errors.length === 0 ? '项目符号格式检查通过' : errors.join('；'),
      { format: errors.length === 0 ? 1 : 0 },
    );
  }

  if (format.type === 'sentences') {
    const actual = countSentences(text);
    const pass = actual === format.count;
    return buildResult(
      pass,
      pass ? 1 : 0,
      pass
        ? `句子数量检查通过：${actual}`
        : `句子数量应为 ${format.count}，实际为 ${actual}`,
      { format: pass ? 1 : 0 },
    );
  }

  return buildResult(
    false,
    0,
    `未知格式类型：${format.type}`,
    { format: 0 },
  );
};
