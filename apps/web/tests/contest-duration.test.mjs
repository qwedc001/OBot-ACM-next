import assert from "node:assert/strict";
import test from "node:test";
import { effectScope, nextTick, reactive } from "vue";

import { useContestForm } from "../src/plugins/contestlist/form.js";
import { formatDuration } from "../src/plugins/contestlist/format.js";

function open(t, mode, item) {
  const props = reactive({ mode, item, modelValue: true });
  const scope = effectScope();
  t.after(() => scope.stop());
  return { props, ...scope.run(() => useContestForm(props)) };
}

const contest = {
  platform: "Example",
  abbr: "Cup",
  name: "Example Cup",
  start_time: 1800000000,
  supplement: "North",
};

for (const [duration, minutes, seconds, label] of [
  [61, 1, 1, "1 分钟 1 秒"],
  [90, 1, 30, "1 分钟 30 秒"],
  [3590, 59, 50, "59 分钟 50 秒"],
  [3600, 60, 0, "1 小时"],
]) {
  test("new contest accepts " + duration + " seconds", (t) => {
    const { form, payload, durationError } = open(t, "create", null);
    assert.equal(payload.value.duration, 18000);
    form.duration_minutes = minutes;
    form.duration_seconds = seconds;
    assert.equal(durationError.value, "");
    assert.equal(payload.value.duration, duration);
    assert.equal(formatDuration(duration), label);
  });

  for (const mode of ["create", "update"]) {
    test(
      mode + " keeps " + duration + " seconds when only location changes",
      async (t) => {
        const source = { ...contest, duration };
        const { form, payload, changes, reset, props } = open(t, mode, source);
        assert.deepEqual(changes.value, []);
        assert.equal(form.duration_minutes, minutes);
        assert.equal(form.duration_seconds, seconds);

        form.supplement = "South";
        assert.deepEqual(changes.value, ["比赛地点"]);
        assert.deepEqual(payload.value, { ...source, supplement: "South" });
        form.duration_seconds = seconds + 1;
        assert.equal(payload.value.duration, duration + 1);
        assert.deepEqual(changes.value, ["时长", "比赛地点"]);
        reset();
        assert.deepEqual(payload.value, source);
        assert.deepEqual(changes.value, []);

        props.modelValue = false;
        await nextTick();
        form.duration_seconds = seconds + 1;
        props.modelValue = true;
        await nextTick();
        assert.deepEqual(payload.value, source);
        assert.deepEqual(changes.value, []);
      },
    );
  }
}

test("own pending seconds seed the editor and reset restores disk seconds", (t) => {
  const { payload, changes, reset, form } = open(t, "update", {
    ...contest,
    duration: 3590,
    pending_changes: [
      { field: "duration", value: "61", mine: true },
      { field: "duration", value: 90, mine: false },
    ],
  });
  assert.equal(payload.value.duration, 61);
  assert.deepEqual(changes.value, []);
  form.supplement = "South";
  assert.deepEqual(changes.value, ["比赛地点"]);
  reset();
  assert.equal(payload.value.duration, 3590);
  assert.deepEqual(changes.value, ["时长"]);
});

test("duration accepts integer seconds between one minute and seven days", (t) => {
  const { form, durationError } = open(t, "create", null);
  for (const [minutes, seconds, valid] of [
    [0, 59, false],
    [1, 0, true],
    [1.5, 0, false],
    [1, 0.5, false],
    [1, undefined, false],
    [1, -1, false],
    [1, 60, false],
    [10079, 59, true],
    [10080, 0, true],
    [10080, 1, false],
  ]) {
    form.duration_minutes = minutes;
    form.duration_seconds = seconds;
    assert.equal(durationError.value === "", valid);
  }
});
