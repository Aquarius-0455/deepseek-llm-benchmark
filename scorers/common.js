function parseMaybeJson(value) {
  if (typeof value === 'string') {
    try {
      return JSON.parse(value);
    } catch {
      return value;
    }
  }
  return value || {};
}

function normalizeText(value) {
  return String(value ?? '')
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, '');
}

function getExpected(context) {
  return parseMaybeJson(context.vars?.expected);
}

function asGroups(value) {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.map((entry) => (Array.isArray(entry) ? entry : [entry]));
}

function matchingGroup(normalizedOutput, group) {
  return group.find((candidate) => {
    const normalizedCandidate = normalizeText(candidate);
    return normalizedCandidate && normalizedOutput.includes(normalizedCandidate);
  });
}

function buildResult(pass, score, reason, namedScores = {}) {
  return {
    pass: Boolean(pass),
    score: Number.isFinite(score) ? score : (pass ? 1 : 0),
    reason,
    namedScores,
  };
}

module.exports = {
  asGroups,
  buildResult,
  getExpected,
  matchingGroup,
  normalizeText,
  parseMaybeJson,
};
