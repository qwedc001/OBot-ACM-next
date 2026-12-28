import { computed, reactive, watch } from "vue";
import { FIELD_ORDER, contestFieldLabel, pendingFieldValue } from "./format.js";

function fields(item) {
  return {
    platform: item?.platform ?? "",
    abbr: item?.abbr ?? "",
    name: item?.name ?? "",
    start_time: Number(item?.start_time ?? 0),
    duration: Number(item?.duration ?? 18000),
    supplement: item?.supplement ?? "",
  };
}

export function useContestForm(props) {
  // 逐字段叠加自己的在途改动。别人的提交只列在抽屉上方供查看。
  const myPendingByField = computed(() => {
    const pending = new Map();
    for (const row of props.item?.pending_changes ?? []) {
      if (!row.mine || !FIELD_ORDER.includes(row.field)) continue;
      if (pendingFieldValue(row, row.field) !== undefined)
        pending.set(row.field, row);
    }
    return pending;
  });

  const baseline = computed(() => {
    const source = { ...props.item };
    for (const [name, row] of myPendingByField.value) {
      source[name] = pendingFieldValue(row, name);
    }
    return fields(source);
  });

  const form = reactive({});

  // 输入框分别保存整分钟与余秒。打开和还原都经过这里，避免丢失原始秒数。
  function fill(item) {
    Object.assign(form, {
      platform: item.platform,
      abbr: item.abbr,
      name: item.name,
      start_ms: item.start_time * 1000,
      duration_minutes: Math.floor(item.duration / 60),
      duration_seconds: item.duration % 60,
      supplement: item.supplement,
      note: "",
    });
  }

  function reset() {
    fill(fields(props.item));
  }

  reset();
  watch(
    () => props.modelValue,
    (open) => {
      if (!open) return;
      fill(baseline.value);
      if (!form.start_ms) form.start_ms = Math.floor(Date.now() / 1000) * 1000;
    },
    { immediate: true },
  );

  const payload = computed(() => ({
    platform: form.platform,
    abbr: form.abbr.trim(),
    name: form.name.trim(),
    start_time: form.start_ms ? Math.floor(Number(form.start_ms) / 1000) : 0,
    duration: form.duration_minutes * 60 + form.duration_seconds,
    supplement: form.supplement.trim(),
  }));

  const durationError = computed(() => {
    if (!Number.isInteger(form.duration_minutes)) return "请填写整数分钟";
    if (
      !Number.isInteger(form.duration_seconds) ||
      form.duration_seconds < 0 ||
      form.duration_seconds > 59
    )
      return "请填写 0 到 59 之间的整数秒";
    if (payload.value.duration < 60 || payload.value.duration > 7 * 24 * 3600)
      return "时长必须在 1 分钟到 7 天之间";
    return "";
  });

  const changes = computed(() =>
    FIELD_ORDER.filter((key) => payload.value[key] !== baseline.value[key]).map(
      contestFieldLabel,
    ),
  );

  return { form, payload, changes, myPendingByField, durationError, reset };
}
