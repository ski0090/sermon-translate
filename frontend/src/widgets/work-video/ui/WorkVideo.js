// 프로젝트 작업 화면 왼쪽: 영상(시각은 플레이어가 보인다)과 키 안내, 그리고 문장 음성을 들려주는 audio. 두 요소는 W.media에 붙여 W.seek·W.play가 쓴다.
// 영상 시각이 바뀌면 지금 문장(W.cursent)을 표시하고 목록을 그 문장으로 굴린다(휠로 직접 굴리는 중이면 두고, 길이 초과만 볼 때도 두고).
// 미리 듣기 중이면 잘라내기 구간을 건너뛰고 문장마다 만든 음성을 들려준다. Space로 재생/멈춤, ←/→로 5초 뒤로/앞으로
import { nextTick, onMounted, onUnmounted, ref } from "vue";
import { VideoPlayer } from "@/shared/ui/index.js";
import { useWork } from "@/entities/project/index.js";

const SEEK = 5;

export default {
  components: { VideoPlayer },
  setup() {
    const W = useWork(),
      player = ref(null),
      audio = ref(null);
    let video = null;
    // 화면을 닫으며 플레이어가 받던 영상을 끊을 때도 이벤트가 오므로 닫은 뒤(video 없음)에는 두고 본다
    function onMeta() {
      if (video && video.currentTime < 0.1) video.currentTime = W.first;
    }
    function onTime() {
      const v = video;
      if (!v) return;
      const t = v.currentTime;
      W.cur = t;
      if (!W.d) return;
      // 미리 듣기 중에는 잘라내기 구간을 건너뛴다
      const cut = W.d.cuts.find((c) => t >= c.start && t < c.end - 0.05);
      if (cut && W.preview) {
        v.currentTime = cut.end;
        return;
      }
      const s = W.d.sentences.find((x) => t >= x.start && t < x.end);
      if (s && W.cursent !== s.id) {
        W.cursent = s.id;
        if (W.filter !== "over" && !W.userScrolling)
          nextTick(() => {
            const el = document.getElementById("s" + s.id);
            if (el) el.scrollIntoView({ block: "nearest" });
          });
        if (W.preview && s.tts) {
          const a = audio.value;
          a.src = W.P("/tts/" + s.tts);
          a.playbackRate = 1;
          a.play().catch(() => {});
        }
      }
    }
    // 플레이어 막대를 누른 뒤의 키는 플레이어가 먼저 받아 여기까지 오지 않는다
    const onKey = (e) => {
      if (
        !video ||
        e.altKey ||
        e.ctrlKey ||
        e.metaKey ||
        /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)
      )
        return;
      if (e.code === "Space") {
        e.preventDefault();
        video.paused ? video.play() : video.pause();
      } else if (e.code === "ArrowLeft" || e.code === "ArrowRight") {
        e.preventDefault();
        const t = video.currentTime + (e.code === "ArrowLeft" ? -SEEK : SEEK);
        video.currentTime = Math.min(Math.max(t, 0), video.duration || t);
      }
    };
    onMounted(() => {
      video = player.value.video;
      W.media.video = video;
      W.media.audio = audio.value;
      addEventListener("keydown", onKey);
    });
    onUnmounted(() => {
      video = W.media.video = W.media.audio = null;
      removeEventListener("keydown", onKey);
    });
    return { W, player, audio, onMeta, onTime };
  },
  template: `<div class="wleft">
      <VideoPlayer ref="player" preload="metadata" :src="W.P('/video')" @loadedmetadata="onMeta" @timeupdate="onTime" />
      <div class="row"><span class="muted">문장을 누르면 그 시점으로 이동합니다. <kbd>Space</kbd> 재생/멈춤 · <kbd>←</kbd><kbd>→</kbd> 5초 · 배속은 ⚙</span></div>
      <audio ref="audio"></audio>
    </div>`,
};
