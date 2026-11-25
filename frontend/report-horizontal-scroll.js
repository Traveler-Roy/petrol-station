import { onBeforeUnmount, onMounted, ref } from 'vue';

export const ReportHorizontalScroll = {
  setup() {
    const bar = ref(null);
    const limit = ref(0);
    const offset = ref(0);
    const bottom = ref(0);
    let viewport, footer, observer;

    function syncOffset() {
      offset.value = viewport.scrollLeft;
    }
    function measure() {
      limit.value = Math.max(0, viewport.scrollWidth - viewport.clientWidth);
      bottom.value = footer?.offsetHeight || 0;
      syncOffset();
    }
    onMounted(() => {
      viewport = bar.value.parentElement.querySelector('.report-paper-scroll');
      footer = bar.value.closest('.preview-shell')?.querySelector('.payment-footer');
      if (typeof ResizeObserver === 'function') {
        observer = new ResizeObserver(measure);
        observer.observe(viewport);
        observer.observe(viewport.querySelector('table'));
        if (footer) observer.observe(footer);
      }
      viewport.addEventListener('scroll', syncOffset, { passive: true });
      window.addEventListener('resize', measure);
      measure();
    });
    onBeforeUnmount(() => {
      observer?.disconnect();
      viewport.removeEventListener('scroll', syncOffset);
      window.removeEventListener('resize', measure);
    });
    function scrollTo(event) {
      viewport.scrollLeft = Number(event.target.value);
    }
    return { bar, limit, offset, bottom, scrollTo };
  },
  template: `<label ref="bar" v-show="limit > 0" class="report-horizontal-scroll" :style="{bottom: bottom+'px'}">
    左右移动<input type="range" min="0" :max="limit" :value="offset" @input="scrollTo" />
  </label>`,
};
