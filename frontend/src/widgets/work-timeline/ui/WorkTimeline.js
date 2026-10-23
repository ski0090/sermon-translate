// 프로젝트 작업 화면 아래 타임라인: 문장, 자막 없음, 찬양 후보, 잘라내기, 길이 초과, 고른 구간, 지금 시각을 그린다.
// 누르면 그 시각으로 가고, 끌면 구간(W.sel)을 고른다. 고른 구간과 후보를 잘라내는 단추는 features/cut-edit
// 휠로 포인터 자리를 두고 확대·축소하고, Shift+휠이나 가로 휠로 옆으로 옮긴다. 확대 중에는 위쪽 띠에 보이는 자리를 그린다
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { fmt } from "@/shared/lib/index.js";
import { useWork } from "@/entities/project/index.js";
import { CutActions } from "@/features/cut-edit/index.js";

// 가장 크게 확대했을 때 보이는 길이(초), 눈금 간격 후보(초)와 눈금 사이 최소 너비(px)
const MIN_SPAN = 10,
  STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600],
  TICK_PX = 60;

export default {
  components: { CutActions },
  setup() {
    const W = useWork(),
      canvas = ref(null),
      zoom = ref(1);
    // 보이는 구간: v0초부터 span초. 영상 길이(D)가 바뀌면 전체로 되돌린다
    const view = { v0: 0, span: 0, D: 0 };
    function clampView() {
      const D = W.d.info.duration;
      if (view.D !== D) Object.assign(view, { v0: 0, span: D, D });
      view.span = Math.min(D, Math.max(Math.min(MIN_SPAN, D), view.span));
      view.v0 = Math.min(D - view.span, Math.max(0, view.v0));
      zoom.value = D / view.span;
    }
    const timeAt = (px) =>
      view.v0 + (px / canvas.value.clientWidth) * view.span;
    function draw() {
      const tl = canvas.value;
      if (!tl || !W.d) return;
      const dpr = devicePixelRatio,
        Wd = tl.clientWidth || 800,
        H = 84;
      if (tl.width !== Wd * dpr) {
        tl.width = Wd * dpr;
        tl.height = H * dpr;
      }
      const ctx = tl.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, Wd, H);
      clampView();
      const d = W.d,
        D = d.info.duration,
        { v0, span } = view,
        x = (t) => ((t - v0) / span) * Wd;
      ctx.fillStyle = "#eceef2";
      ctx.fillRect(0, 0, Wd, H);
      d.ranges.gaps.forEach((g) => {
        ctx.fillStyle = "#c3c8d0";
        ctx.fillRect(x(g.start), 0, Math.max(1, x(g.end) - x(g.start)), H);
      });
      d.ranges.lyrics.forEach((g) => {
        ctx.fillStyle = "rgba(228,180,0,.55)";
        ctx.fillRect(x(g.start), 0, Math.max(1, x(g.end) - x(g.start)), H);
      });
      d.sentences.forEach((s) => {
        ctx.fillStyle = s.tts ? "#5b8def" : "#9db6f2";
        ctx.fillRect(
          x(s.start),
          26,
          Math.max(1, x(s.end) - x(s.start) - 0.5),
          32,
        );
      });
      const pm = Object.fromEntries(W.plan.map((p) => [p.sid, p]));
      d.sentences.forEach((s) => {
        const p = pm[s.id];
        if (p && (p.overflow || p.fixed_overflow)) {
          ctx.fillStyle = p.fixed_overflow ? "#b91c1c" : "#f59e0b";
          ctx.fillRect(x(s.start), 22, Math.max(2, x(s.end) - x(s.start)), 3);
        }
      });
      d.cuts.forEach((c) => {
        ctx.fillStyle = "rgba(214,69,93,.45)";
        ctx.fillRect(x(c.start), 0, Math.max(1, x(c.end) - x(c.start)), H);
        ctx.strokeStyle = "#d6455d";
        ctx.strokeRect(
          x(c.start) + 0.5,
          0.5,
          Math.max(1, x(c.end) - x(c.start)) - 1,
          H - 1,
        );
      });
      if (W.sel) {
        ctx.fillStyle = "rgba(245,158,11,.35)";
        ctx.fillRect(x(W.sel[0]), 0, Math.max(1, x(W.sel[1]) - x(W.sel[0])), H);
      }
      ctx.fillStyle = "#6b7280";
      ctx.font = "11px sans-serif";
      const step =
        STEPS.find((s) => (s / span) * Wd >= TICK_PX) || STEPS.at(-1);
      for (let m = Math.ceil(v0 / step) * step; m < v0 + span; m += step) {
        ctx.fillRect(x(m), H - 14, 1, 14);
        ctx.fillText(fmt(m), x(m) + 3, H - 3);
      }
      ctx.fillStyle = "#111";
      ctx.fillRect(x(W.cur || 0) - 1, 0, 2, H);
      if (span < D) {
        ctx.fillStyle = "rgba(17,17,17,.12)";
        ctx.fillRect(0, 0, Wd, 4);
        ctx.fillStyle = "rgba(17,17,17,.55)";
        ctx.fillRect((v0 / D) * Wd, 0, Math.max(4, (span / D) * Wd), 4);
      }
    }
    watch(() => [W.d, W.plan, W.sel, W.cur], draw, { flush: "post" });
    let dragStart = null,
      dragT = 0,
      dragMoved = false;
    // 지금 시각이 보이는 구간 밖으로 나가면(재생으로 넘거나 다른 곳으로 옮기면) 따라간다. 재생 중에 옆으로 옮겨 둔 것은 두고 본다
    watch(
      () => W.cur,
      (t = 0, old = 0) => {
        if (!W.d || dragStart !== null) return;
        const seen = (s) => s >= view.v0 && s <= view.v0 + view.span;
        if (seen(t) || (!seen(old) && Math.abs(t - old) < 1)) return;
        view.v0 = t - view.span * 0.1;
        clampView();
      },
    );
    function tlWheel(e) {
      if (!W.d) return;
      const Wd = canvas.value.clientWidth,
        unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? Wd : 1;
      let dx = e.deltaX * unit,
        dy = e.deltaY * unit;
      if (e.shiftKey && !dx) [dx, dy] = [dy, 0];
      if (Math.abs(dx) > Math.abs(dy)) view.v0 += (dx / Wd) * view.span;
      else {
        // 포인터 아래 시각이 그 자리에 머물도록 확대·축소한다
        const t = timeAt(e.offsetX);
        view.span *= Math.exp(dy * 0.003);
        clampView();
        view.v0 = t - (e.offsetX / Wd) * view.span;
      }
      clampView();
      draw();
    }
    function resetZoom() {
      view.span = W.d.info.duration;
      clampView();
      draw();
    }
    function tlDown(e) {
      dragStart = e.offsetX;
      dragT = timeAt(e.offsetX);
      dragMoved = false;
    }
    function tlMove(e) {
      if (dragStart === null || !W.d) return;
      const D = W.d.info.duration;
      if (Math.abs(e.offsetX - dragStart) > 3) dragMoved = true;
      if (!dragMoved) return;
      const t = timeAt(e.offsetX);
      W.sel = [
        Math.max(0, Math.min(dragT, t)),
        Math.min(D, Math.max(dragT, t)),
      ];
    }
    function tlUp() {
      if (dragStart === null || !W.d) return;
      if (!dragMoved) {
        W.sel = null;
        W.seek(dragT);
      }
      dragStart = null;
    }
    const selInfo = computed(() =>
      W.sel
        ? `선택: ${fmt(W.sel[0])} – ${fmt(W.sel[1])} (${Math.round(W.sel[1] - W.sel[0])}초)`
        : "끌어서 구간 선택 · 휠로 확대·축소 · Shift+휠로 옆으로",
    );
    // 프로젝트를 받은 뒤에 붙으므로 처음 한 번은 직접 그린다
    onMounted(() => {
      addEventListener("mouseup", tlUp);
      addEventListener("resize", draw);
      draw();
    });
    onUnmounted(() => {
      removeEventListener("mouseup", tlUp);
      removeEventListener("resize", draw);
    });
    return { canvas, zoom, tlDown, tlMove, tlWheel, resetZoom, selInfo };
  },
  template: `<div class="wbottom">
      <canvas ref="canvas" class="timeline" @mousedown="tlDown" @mousemove="tlMove" @wheel.prevent="tlWheel"></canvas>
      <div class="tlbar">
        <span class="legend"><span><i style="background:#5b8def"></i>문장</span><span><i style="background:var(--cut)"></i>잘라내기</span><span><i style="background:var(--gap)"></i>자막 없음</span><span><i style="background:var(--lyric)"></i>찬양 후보</span><span><i style="background:#f59e0b"></i>선택</span></span>
        <span class="muted">{{selInfo}}</span>
        <button v-if="zoom > 1.01" class="small" @click="resetZoom">전체 보기 ({{zoom.toFixed(1)}}배)</button>
        <CutActions/>
      </div>
    </div>`,
};
