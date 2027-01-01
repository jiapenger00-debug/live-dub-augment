<script setup lang="ts">
import Icon from "./Icon.vue";

// tone marks a value that needs a look; it always comes with an icon and a word (toneLabel), never color alone
defineProps<{ label: string; value: string; unit?: string; sub?: string; tone?: "warning" | "critical";
  toneLabel?: string; live?: boolean }>();
</script>

<template>
  <div class="kpi" :class="tone">
    <div class="lbl">
      <span>{{ label }}</span>
      <span v-if="tone" class="chip" :class="tone"><Icon :name="tone === 'critical' ? 'error' : 'alert'" :size="12" />{{ toneLabel }}</span>
    </div>
    <div class="val"><b :class="{ num: live }">{{ value }}</b><span v-if="unit" class="unit">{{ unit }}</span></div>
    <div v-if="sub" class="sub">{{ sub }}</div>
  </div>
</template>

<style scoped>
.kpi { min-width: 0; padding: 10px 14px 11px; border-radius: 0; background: transparent; }
.kpi.warning, .kpi.critical { box-shadow: none; }
/* in a narrow column the tag drops below the label instead of squeezing it onto several lines, and the note wraps
   instead of cutting off the counts at its end (e.g. the failed count at the end of the dub card's note) */
.lbl { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-start; gap: 2px 6px; font-size: 11.5px;
  color: var(--ink-3); min-height: 20px; }
.lbl .chip { height: 18px; padding: 0 5px; font-size: 10.5px; }
.val { display: flex; align-items: baseline; gap: 3px; margin-top: 1px; white-space: nowrap; }
.val b { font: 600 22px/1.15 var(--font-display); letter-spacing: -0.02em; font-variant-numeric: tabular-nums; }
.unit { font-size: 12px; color: var(--ink-2); }
.sub { margin-top: 2px; font-size: 11.5px; line-height: 1.45; color: var(--ink-3); overflow-wrap: anywhere; }
</style>
