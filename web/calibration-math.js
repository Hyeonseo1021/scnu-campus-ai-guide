"use strict";

function sustainedPeak(levels, windowFrames = 4) {
  if (levels.length < windowFrames) return 0;
  let peak = 0;
  for (let start = 0; start <= levels.length - windowFrames; start += 1) {
    let minimum = Infinity;
    for (let offset = 0; offset < windowFrames; offset += 1) {
      minimum = Math.min(minimum, levels[start + offset]);
    }
    peak = Math.max(peak, minimum);
  }
  return peak;
}

function recommendThreshold(nearValues, farValues) {
  if (nearValues.length < 2 || farValues.length < 2) {
    return {status: "need_more"};
  }
  const nearMinimum = Math.min(...nearValues);
  const farMaximum = Math.max(...farValues);
  if (nearMinimum < 0.004) {
    return {status: "quiet", nearMinimum, farMaximum};
  }
  if (nearMinimum <= farMaximum * 1.25) {
    return {status: "overlap", nearMinimum, farMaximum};
  }
  return {
    status: "separated",
    nearMinimum,
    farMaximum,
    threshold: (nearMinimum + farMaximum) / 2,
  };
}

const CalibrationMath = {sustainedPeak, recommendThreshold};
if (typeof module !== "undefined") module.exports = CalibrationMath;
