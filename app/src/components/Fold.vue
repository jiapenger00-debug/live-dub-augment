<script setup lang="ts">
// A card that folds to its header: the icon and title on the left, a summary on the right (where the part runs and
// its state), the body below when open. The whole header is one disclosure button.
import Icon from "./Icon.vue";

defineProps<{ id: string; icon: string; title: string; sub?: string }>();
const open = defineModel<boolean>("open", { default: false });
</script>

<template>
  <section class="fold card" :class="{ open }">
    <h2 class="fh">
      <button :id="`${id}-h`" class="fbtn" :aria-expanded="open" :aria-controls="`${id}-b`" @click="open = !open">
        <span class="si"><Icon :name="icon" :size="16" /></span>
        <span class="tt">{{ title }}</span>
        <span v-if="sub" class="sub">{{ sub }}</span>
        <span class="aside"><slot name="aside" /></span>
        <Icon name="down" :size="14" class="chev" />
      </button>
    </h2>
    <div v-show="open" :id="`${id}-b`" class="fb" role="region" :aria-labelledby="`${id}-h`"><slot /></div>
  </section>
</template>

<style scoped>
.fold { flex: none; overflow: hidden; border-bottom: 1px solid var(--border); }
.fh { font: inherit; }
.fbtn { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 54px; padding: 12px 0; border: 0;
  background: none; font: inherit; color: inherit; text-align: left; cursor: pointer; }
.fbtn:hover { background: var(--surface-2); }
.fbtn:focus-visible { outline-offset: -2px; border-radius: 2px; }
.si { width: 20px; height: 20px; display: grid; place-items: center; color: var(--ink-3); flex: none; }
.open .si { color: var(--accent); }
.tt { font: 600 15px/1.25 var(--font-display); white-space: nowrap; }
.sub { min-width: 0; flex: 1; font-size: 12.5px; color: var(--ink-3); overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; }
.aside { display: flex; align-items: center; gap: 12px; margin-left: auto; flex: none; }
.chev { color: var(--ink-3); flex: none; transition: transform .15s; }
.open .chev { transform: rotate(180deg); }
.fb { padding: 0 0 18px 32px; border-top: 0; }
@container (max-width: 640px) {
  .sub { display: none; }
  .fb { padding-left: 0; }
}
</style>
