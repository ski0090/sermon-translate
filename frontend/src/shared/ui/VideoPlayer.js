// 영상 플레이어: <video>를 Plyr(vendor/plyr.esm.min.js)로 감싸 배속(⚙), 큰 재생 단추, 키보드를 더한다.
// 플레이어 단추나 막대를 누른 뒤에는 ←/→ 5초, ↑/↓ 소리, K 재생/멈춤, M 소리 끄기, F 전체 화면, 0~9 그 비율 자리로 간다.
// 넘긴 속성과 이벤트(src, preload, @timeupdate 등)는 그대로 <video>에 붙고, 부르는 쪽은 ref의 video로 <video> 요소를 쓴다.
// compact는 좁은 칸(쇼츠 세로 영상)에 맞게 단추를 줄인다
import { onBeforeUnmount, onMounted, ref } from "vue";
import Plyr from "plyr";

// 작업 화면의 영상 칸은 500px 남짓이라 진행 막대가 넉넉하게 단추를 고른다(5초 앞뒤는 키보드로)
const FULL = [
  "play-large",
  "play",
  "progress",
  "current-time",
  "duration",
  "mute",
  "volume",
  "settings",
  "fullscreen",
];
// 쇼츠 칸은 234px라 배속은 빼고 진행 막대에 자리를 준다
const COMPACT = [
  "play-large",
  "play",
  "progress",
  "current-time",
  "mute",
  "fullscreen",
];
const I18N = {
  restart: "처음부터",
  rewind: "{seektime}초 뒤로",
  play: "재생",
  pause: "멈춤",
  fastForward: "{seektime}초 앞으로",
  seek: "이동",
  seekLabel: "{currentTime} / {duration}",
  played: "재생됨",
  buffered: "받음",
  currentTime: "지금 시각",
  duration: "길이",
  volume: "소리 크기",
  mute: "소리 끄기",
  unmute: "소리 켜기",
  enableCaptions: "자막 켜기",
  disableCaptions: "자막 끄기",
  download: "내려받기",
  enterFullscreen: "전체 화면",
  exitFullscreen: "전체 화면 끝내기",
  frameTitle: "{title} 플레이어",
  captions: "자막",
  settings: "설정",
  pip: "작은 창으로 보기",
  menuBack: "앞 메뉴로",
  speed: "배속",
  normal: "보통",
  quality: "화질",
  loop: "반복",
  start: "시작",
  end: "끝",
  all: "모두",
  reset: "처음으로",
  disabled: "끔",
  enabled: "켬",
  advertisement: "광고",
};

export default {
  inheritAttrs: false,
  props: { compact: Boolean },
  setup(props, { expose }) {
    const video = ref(null);
    let player = null;
    onMounted(() => {
      player = new Plyr(video.value, {
        controls: props.compact ? COMPACT : FULL,
        settings: ["speed"],
        // 배속 메뉴가 작업 화면의 영상 높이(300px 남짓)를 넘지 않게 고른다
        speed: { selected: 1, options: [0.5, 0.75, 1, 1.25, 1.5, 2] },
        seekTime: 5,
        invertTime: false,
        toggleInvert: false,
        tooltips: { controls: true, seek: true },
        // 소리 끔을 기억하면 미리 듣기(영상 소리 끔) 중에 닫은 영상이 다음에 소리 없이 열린다
        storage: { enabled: false },
        // 그림과 닫을 때 받던 영상을 끊는 빈 영상을 바깥(cdn.plyr.io)에서 받지 않는다
        iconUrl: "/vendor/plyr.svg",
        blankVideo: "data:video/mp4;base64,",
        i18n: I18N,
      });
    });
    // Plyr가 <video>를 감싼 틀을 걷어 원래 자리로 돌려놓은 뒤 Vue가 지운다
    onBeforeUnmount(() => player && player.destroy());
    expose({ video });
    return { video };
  },
  template: `<div class="player"><video ref="video" v-bind="$attrs"></video></div>`,
};
