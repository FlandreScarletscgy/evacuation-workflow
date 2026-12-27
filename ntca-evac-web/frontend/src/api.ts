import type { PlaybackPayload, RunStatus, ScenePayload } from './types/playback'

async function requestJson<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options)
  if (!response.ok) {
    const message = await response.text()
    throw new Error(`${response.status} ${response.statusText}: ${message}`)
  }
  return response.json() as Promise<T>
}

export function fetchScene(): Promise<ScenePayload> {
  return requestJson<ScenePayload>('/api/scene')
}

export async function createRun(input: {
  count: number
  seed: number
  max_steps: number
  seconds_per_step: number
  parallel_workers: number
}): Promise<string> {
  const result = await requestJson<{ id: string }>('/api/runs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
  return result.id
}

export function fetchRunStatus(id: string): Promise<RunStatus> {
  return requestJson<RunStatus>(`/api/runs/${id}`)
}

export function fetchRunResult(id: string): Promise<PlaybackPayload> {
  return requestJson<PlaybackPayload>(`/api/runs/${id}/result`)
}

export function wait(milliseconds: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds))
}
