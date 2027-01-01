<script setup lang="ts">
import { computed } from "vue";
import { gb } from "../lib/format";
import { live, onAir, session } from "../stores/live";
import Icon from "./Icon.vue";

export type View = "live" | "history" | "services" | "settings";
const view = defineModel<View>({ required: true });

const items: { id: View; label: string }[] = [
  { id: "live", label: "观看" },
  { id: "history", label: "历史" },
  { id: "services", label: "环境" },
  { id: "settings", label: "设置" },
];

const gpu = computed(() => live.status?.gpu ?? {});
const gpuPct = computed(() => gpu.value.total_mb ? Math.min(100, (100 * (gpu.value.used_mb ?? 0)) / gpu.value.total_mb) : 0);
const svcTrouble = computed(() => Object.values(live.status?.services ?? {}).some((s) => s.error) ||
  (live.doctor !== null && !live.doctor.ok));
const starting = computed(() => ["starting", "stopping"].includes(session.value?.state ?? ""));

/** the state text beside a nav label, also used for the button's accessible name */
function stateLabel(id: View) {
  if (id === "live") return onAir.value ? "翻译中" : starting.value ? "准备中" : "";
  if (id === "services" && svcTrouble.value) return "需处理";
  return "";
}
function badgeText(id: View) {
  const s = stateLabel(id);
  if (id === "live") return s ? `，正在${s === "准备中" ? "准备" : "翻译"}` : "";
  return s ? `，${s}` : "";
}
</script>

<template>
  <header class="topbar">
    <div class="brand" title="声影同传 · 外语直播实时翻译">
      <img src="/logo.svg" width="26" height="26" alt="声影同传" />
      <span class="name">声影同传</span>
      <span class="tag mono">live-dub</span>
    </div>
    <nav class="nav" aria-label="主导航">
      <button v-for="it in items" :key="it.id" class="item" :class="{ on: view === it.id }"
              :aria-current="view === it.id ? 'page' : undefined" :aria-label="it.label + badgeText(it.id)"
              @click="view = it.id">
        {{ it.label }}
        <span v-if="stateLabel(it.id)" class="state" :class="{ air: it.id === 'live' && onAir, busy: it.id === 'live' && !onAir, bad: it.id === 'services' }">
          <i v-if="it.id === 'live' && onAir" />{{ stateLabel(it.id) }}
        </span>
      </button>
    </nav>
    <span class="sp" />
    <div v-if="gpu.total_mb" class="gpu" :title="`显存 ${gb(gpu.used_mb)} / ${gb(gpu.total_mb)} GB · GPU 占用 ${gpu.util ?? '—'}%`">
      <span class="lbl">显存</span>
      <span class="bar"><i :style="{ width: gpuPct + '%' }" /></span>
      <span class="val num">{{ gb(gpu.used_mb) }}/{{ gb(gpu.total_mb) }} GB</span>
    </div>
    <div class="link" :class="{ off: !live.link }" :title="live.link ? '已连接后端 127.0.0.1:8090' : '无法连接后端 127.0.0.1:8090'">
      <Icon :name="live.link ? 'plug' : 'alert'" :size="13" />
      <span>{{ live.link ? "已连接" : "未连接" }}</span>
    </div>
  </header>
</template>

<style scoped>
.topbar { height: 48px; flex: none; display: flex; align-items: stretch; gap: 4px; padding: 0 16px;
  border-bottom: 1px solid var(--border); background: var(--plane); }
.brand { display: flex; align-items: center; gap: 8px; padding-right: 18px; margin-right: 10px;
  border-right: 1px solid var(--border); }
.brand img { display: block; width: 26px; height: 26px; }
.name { font: 600 14px/1 var(--font-display); letter-spacing: .01em; white-space: nowrap; }
.tag { font-size: 10.5px; color: var(--ink-3); letter-spacing: .02em; }
.nav { display: flex; align-items: stretch; }
.item { position: relative; display: inline-flex; align-items: center; gap: 6px; height: 100%; padding: 0 13px;
  border: 0; background: transparent; color: var(--ink-2); font: inherit; cursor: pointer; white-space: nowrap; }
.item:hover { color: var(--ink-1); background: var(--surface-2); }
.item.on { color: var(--ink-1); }
.item.on::after { content: ""; position: absolute; left: 13px; right: 13px; bottom: 0; height: 2px; background: var(--accent); }
.state { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; line-height: 1; padding: 3px 5px;
  border-radius: 2px; font-weight: 500; }
.state.air { background: var(--onair); color: #fff; }
.state.busy { background: var(--warning-soft); color: var(--warning); }
.state.bad { background: var(--critical-soft); color: var(--critical-text); }
/* unslop-anything-ignore status-dot, decorative-pulse: the dot sits in the 翻译中 tag */
.state i { width: 5px; height: 5px; border-radius: 50%; background: #fff; animation: pulse 1.6s ease-in-out infinite; }
.sp { flex: 1; }
.gpu { display: flex; align-items: center; gap: 8px; padding: 0 14px; border-left: 1px solid var(--border); }
.gpu .lbl { font-size: 11px; color: var(--ink-3); }
.gpu .bar { width: 44px; height: 3px; background: var(--surface-3); overflow: hidden; }
.gpu .bar i { display: block; height: 100%; background: var(--ink-2); }
.gpu .val { font-size: 11.5px; color: var(--ink-2); }
.link { display: inline-flex; align-items: center; gap: 5px; padding: 0 0 0 14px; border-left: 1px solid var(--border);
  font-size: 11.5px; color: var(--ink-3); }
.link .ic { color: var(--good); }
.link.off { color: var(--ink-1); }
.link.off .ic { color: var(--critical); }
</style>
