<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { TwinScene } from '../lib/TwinScene'
import type { PlaybackFrame, ScenePayload } from '../types/playback'

const props = defineProps<{
  scene: ScenePayload | null
  fromFrame: PlaybackFrame | null
  toFrame: PlaybackFrame | null
  alpha: number
  floorId: string
  exploded: boolean
}>()

const canvas = ref<HTMLCanvasElement | null>(null)
let twin: TwinScene | null = null

onMounted(() => {
  if (!canvas.value) return
  twin = new TwinScene(canvas.value)
  if (props.scene) twin.load(props.scene)
  twin.setFloor(props.floorId)
  twin.setExploded(props.exploded)
})

watch(
  () => props.scene,
  (scene) => {
    if (scene && twin) twin.load(scene)
  },
)

watch(
  () => [props.fromFrame, props.toFrame, props.alpha] as const,
  ([from, to, alpha]) => {
    if (from && to && twin) twin.setPlayback(from, to, alpha)
  },
)

watch(() => props.floorId, (floorId) => twin?.setFloor(floorId))
watch(() => props.exploded, (value) => twin?.setExploded(value))

function resetCamera(): void {
  twin?.resetCamera()
}

defineExpose({ resetCamera })

onBeforeUnmount(() => {
  twin?.dispose()
  twin = null
})
</script>

<template>
  <canvas ref="canvas" class="twin-canvas" aria-label="疏散三维数字孪生视图" />
</template>
