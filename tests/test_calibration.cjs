const assert = require("node:assert/strict");
const {sustainedPeak, recommendThreshold} = require("../web/calibration-math.js");

assert.equal(sustainedPeak([0.001, 0.03, 0.02, 0.04, 0.025], 4), 0.02);
assert.equal(sustainedPeak([0.03, 0.02, 0.01], 4), 0);

const separated = recommendThreshold([0.025, 0.03], [0.008, 0.01]);
assert.equal(separated.status, "separated");
assert.equal(separated.threshold, 0.0175);
assert.equal(recommendThreshold([0.025], [0.01, 0.012]).status, "need_more");
assert.equal(recommendThreshold([0.018, 0.02], [0.014, 0.015]).status, "overlap");
assert.equal(recommendThreshold([0.003, 0.004], [0.001, 0.002]).status, "quiet");

console.log("Calibration threshold comparison: OK");
