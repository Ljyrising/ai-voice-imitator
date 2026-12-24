import { computed, ref } from 'vue'

/** One shared HTMLAudioElement for voice reference previews across pages. */
const playingId = ref<string | null>(null)
let audio: HTMLAudioElement | null = null

function cleanup() {
  if (audio) {
    audio.onended = null
    audio.onerror = null
    audio.pause()
    audio = null
  }
  playingId.value = null
}

export function useVoicePreview() {
  function stop() {
    cleanup()
  }

  async function toggle(voiceId: string, url: string | null): Promise<boolean> {
    if (playingId.value === voiceId) {
      cleanup()
      return true
    }
    cleanup()
    if (!url) return false
    const instance = new Audio(url)
    audio = instance
    playingId.value = voiceId
    instance.onended = () => {
      if (audio === instance) cleanup()
    }
    instance.onerror = () => {
      if (audio === instance) cleanup()
    }
    try {
      await instance.play()
      return true
    } catch {
      if (audio === instance) cleanup()
      return false
    }
  }

  return {
    playingId,
    isPlaying: (voiceId: string) => computed(() => playingId.value === voiceId).value,
    toggle,
    stop,
  }
}
