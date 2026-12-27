<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import TwinViewport from './components/TwinViewport.vue'
import { createRun, fetchRunResult, fetchRunStatus, fetchScene, wait } from './api'
import type {
  PlaybackFrame,
  PlaybackPayload,
  ScenePayload,
} from './types/playback'

const scene = ref<ScenePayload | null>(null)
const playback = ref<PlaybackPayload | null>(null)
const loadState = ref<'booting' | 'simulating' | 'ready' | 'error'>('booting')
const statusText = ref('正在加载三维场景')
const errorText = ref('')
const selectedFloor = ref('all')
const exploded = ref(true)
const playing = ref(false)
const speed = ref(1)
const playhead = ref(0)
const twinViewport = ref<InstanceType<typeof TwinViewport> | null>(null)

let animationId = 0
let previousTimestamp = 0

const maxPlayhead = computed(() => Math.max(0, (playback.value?.frames.length ?? 1) - 1))
const frameIndex = computed(() => Math.min(maxPlayhead.value, Math.floor(playhead.value)))
const nextFrameIndex = computed(() => Math.min(maxPlayhead.value, frameIndex.value + 1))
const frameAlpha = computed(() => playhead.value - frameIndex.value)
const fromFrame = computed<PlaybackFrame | null>(() => playback.value?.frames[frameIndex.value] ?? null)
const toFrame = computed<PlaybackFrame | null>(() => playback.value?.frames[nextFrameIndex.value] ?? fromFrame.value)
const totalSeconds = computed(() => maxPlayhead.value * (playback.value?.secondsPerStep ?? 0))
const currentSeconds = computed(() => playhead.value * (playback.value?.secondsPerStep ?? 0))

function formatTime(seconds: number): string {
  if (!Number.isFinite(seconds)) return '00:00'
  const minutes = Math.floor(seconds / 60)
  const remainder = Math.floor(seconds % 60)
  return `${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`
}

function floorLabel(name: string): string {
  const match = name.match(/Floor\s+(-?\d+(?:\.\d+)?)\s*m/i)
  return match ? `${match[1]}m` : name
}

function frameLoop(timestamp: number): void {
  if (!previousTimestamp) previousTimestamp = timestamp
  const delta = Math.min(0.1, (timestamp - previousTimestamp) / 1000)
  previousTimestamp = timestamp
  if (playing.value && playback.value) {
    playhead.value += (delta * speed.value) / playback.value.secondsPerStep
    if (playhead.value >= maxPlayhead.value) {
      playhead.value = maxPlayhead.value
      playing.value = false
    }
  }
  animationId = requestAnimationFrame(frameLoop)
}

async function startRun(): Promise<void> {
  loadState.value = 'simulating'
  statusText.value = '正在生成疏散过程'
  errorText.value = ''
  playing.value = false
  playhead.value = 0
  try {
    const jobId = await createRun({
      count: 160,
      seed: 17,
      max_steps: 800,
      seconds_per_step: 0.71,
      parallel_workers: 2,
    })
    for (;;) {
      const status = await fetchRunStatus(jobId)
      if (status.status === 'failed') throw new Error(status.error ?? 'NTCA 仿真失败')
      if (status.status === 'completed') break
      await wait(180)
    }
    playback.value = await fetchRunResult(jobId)
    loadState.value = 'ready'
    playing.value = true
  } catch (error) {
    loadState.value = 'error'
    errorText.value = error instanceof Error ? error.message : String(error)
    statusText.value = '疏散过程不可用'
  }
}

async function bootstrap(): Promise<void> {
  loadState.value = 'booting'
  statusText.value = '正在加载三维场景'
  errorText.value = ''
  try {
    scene.value = await fetchScene()
    await startRun()
  } catch (error) {
    loadState.value = 'error'
    errorText.value = error instanceof Error ? error.message : String(error)
    statusText.value = '三维场景不可用'
  }
}

function togglePlayback(): void {
  if (!playback.value) return
  if (playhead.value >= maxPlayhead.value) playhead.value = 0
  playing.value = !playing.value
}

function restartPlayback(): void {
  playhead.value = 0
  playing.value = true
}

watch(selectedFloor, (floorId) => {
  exploded.value = floorId === 'all'
})

onMounted(() => {
  animationId = requestAnimationFrame(frameLoop)
  void bootstrap()
})

onBeforeUnmount(() => cancelAnimationFrame(animationId))
</script>

<template>
  <div class="viewer-shell">
    <main class="scene-stage">
      <TwinViewport
        ref="twinViewport"
        :scene="scene"
        :from-frame="fromFrame"
        :to-frame="toFrame"
        :alpha="frameAlpha"
        :floor-id="selectedFloor"
        :exploded="exploded"
      />

      <nav class="view-toolbar" aria-label="三维视图控制">
        <div class="floor-switcher" aria-label="楼层">
          <button
            :class="{ active: selectedFloor === 'all' }"
            title="显示全部楼层"
            @click="selectedFloor = 'all'"
          >
            ALL
          </button>
          <button
            v-for="floor in [...(scene?.floors || [])].reverse()"
            :key="floor.id"
            :class="{ active: selectedFloor === floor.id }"
            :title="floor.name"
            @click="selectedFloor = floor.id"
          >
            {{ floorLabel(floor.name) }}
          </button>
        </div>
        <span class="toolbar-divider"></span>
        <button
          class="tool-button"
          :class="{ active: exploded }"
          :disabled="selectedFloor !== 'all'"
          title="切换楼层展开间距"
          @click="exploded = !exploded"
        >
          分层
        </button>
        <button class="tool-button" title="重置三维视角" @click="twinViewport?.resetCamera()">
          复位
        </button>
      </nav>

      <div v-if="loadState !== 'ready'" class="loading-overlay">
        <div v-if="loadState !== 'error'" class="loading-spinner"></div>
        <div v-else class="error-mark">!</div>
        <strong>{{ statusText }}</strong>
        <span>{{ errorText || '请稍候' }}</span>
        <button v-if="loadState === 'error'" @click="bootstrap">重新加载</button>
      </div>

      <div v-if="playback" class="playback-dock">
        <button class="round-control" :title="playing ? '暂停' : '播放'" @click="togglePlayback">
          {{ playing ? 'Ⅱ' : '▶' }}
        </button>
        <button class="reset-control" title="从头播放" @click="restartPlayback">↺</button>
        <div class="time-readout">
          <strong>{{ formatTime(currentSeconds) }}</strong>
          <span>/ {{ formatTime(totalSeconds) }}</span>
        </div>
        <input
          v-model.number="playhead"
          class="playback-range"
          type="range"
          min="0"
          :max="maxPlayhead"
          step="0.01"
          aria-label="疏散回放进度"
        />
        <div class="speed-switcher" aria-label="播放速度">
          <button
            v-for="option in [0.5, 1, 2, 4]"
            :key="option"
            :class="{ active: speed === option }"
            @click="speed = option"
          >
            ×{{ option }}
          </button>
        </div>
      </div>
    </main>
  </div>
</template>
