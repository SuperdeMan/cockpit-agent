import { router, useFocusEffect, useLocalSearchParams } from 'expo-router'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AppState, Text, View } from 'react-native'
import { useStore } from 'zustand'
import { developmentDiagnosticsEnabled } from '@/core/diagnostics'
import { settingsStore } from '@/core/settings/store'
import { ChatMessageList } from '@/features/chat/ChatMessageList'
import { ChatBenchmarkMeter, SAMPLE_INTERVAL_MS, STREAM, transcript } from '@/features/chat/benchmarkWorkload'
import { Pill } from '@/ui/Pill'
import { usePalette, type Palette } from '@/ui/theme'

const silent = () => {}

function MeterControls({ meter, p }: { meter: ChatBenchmarkMeter; p: Palette }) {
  const timer = useRef<ReturnType<typeof setInterval> | null>(null)
  const [running, setRunning] = useState(false)
  const [result, setResult] = useState<(ReturnType<ChatBenchmarkMeter['finish']> & { ended_by: string }) | null>(null)
  const finish = useCallback((now: number, reason: 'stop' | 'limit' | 'hidden') => {
    if (timer.current === null) return
    clearInterval(timer.current)
    timer.current = null
    setResult({ ...meter.finish(now), ended_by: reason })
    setRunning(false)
  }, [meter])
  useFocusEffect(useCallback(() => {
    const subscription = AppState.addEventListener('change', (state) => {
      if (state !== 'active') finish(performance.now(), 'hidden')
    })
    return () => { subscription.remove(); finish(performance.now(), 'hidden') }
  }, [finish]))
  const toggle = () => {
    if (timer.current !== null) { finish(performance.now(), 'stop'); return }
    meter.start(performance.now())
    setResult(null)
    setRunning(true)
    timer.current = setInterval(() => {
      const now = performance.now()
      if (meter.tick(now)) finish(now, 'limit')
    }, SAMPLE_INTERVAL_MS)
  }
  return (
    <View style={{ paddingHorizontal: 12 }}>
      <Pill p={p} testID="benchmark-measure" label={running ? '结束采样' : '开始采样'} onPress={toggle} />
      {result ? <Text testID="benchmark-metrics" style={{ color: p.fg2 }}>{JSON.stringify(result)}</Text> : null}
    </View>
  )
}

function Benchmark({ count, rich, measured }: { count: number; rich: boolean; measured: boolean }) {
  const { settings } = useStore(settingsStore)
  const p = usePalette(settings)
  const history = useMemo(() => transcript(count, rich), [count, rich])
  const [meter] = useState(() => measured ? new ChatBenchmarkMeter() : null)
  const [shown, setShown] = useState<number | null>(null)
  const running = shown !== null && shown < STREAM.length
  useEffect(() => {
    if (!running) return
    const timer = setInterval(() => setShown((n) => Math.min((n ?? 0) + 3, STREAM.length)), 32)
    return () => clearInterval(timer)
  }, [running])
  const messages = useMemo(() => {
    if (shown === null) return history
    const last = history[history.length - 1]
    return [...history.slice(0, -1), { ...last, text: STREAM.slice(0, shown), streaming: running }]
  }, [history, shown, running])

  return (
    <View style={{ flex: 1, backgroundColor: p.bg }}>
      <View style={{ padding: 12, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
        <Text testID="benchmark-count" style={{ flex: 1, color: p.fg1 }}>{count} 条合成消息</Text>
        <Pill p={p} testID="benchmark-toggle" label={count === 50 ? '改用 500 条' : '改用 50 条'}
          onPress={() => router.setParams({ count: count === 50 ? '500' : '50' })} />
        <Pill p={p} testID="benchmark-stream" label={running ? '停止分片' : '播放分片'}
          onPress={() => setShown(running ? null : 0)} />
      </View>
      {rich ? <Text testID="benchmark-profile" style={{ paddingHorizontal: 12, color: p.fg2 }}>长文与嵌套卡片</Text> : null}
      {meter ? <MeterControls meter={meter} p={p} /> : null}
      <ChatMessageList data={messages} p={p} fontScale={settings.fontScale} singleColumn onCommitLayoutEffect={meter?.onListCommit}
        bubbleProps={() => ({ loops: false, driving: false, onSend: silent })} />
    </View>
  )
}

export default function ChatBenchmarkScreen() {
  const { count, profile, metrics } = useLocalSearchParams<{ count?: string; profile?: string; metrics?: string }>()
  if (!developmentDiagnosticsEnabled()) return <Text testID="diagnostics-unavailable">此入口仅在开发包开放。</Text>
  const size = count === '50' ? 50 : 500
  const rich = profile === 'rich'
  const measured = metrics === '1'
  return <Benchmark key={`${size}-${rich}-${measured}`} count={size} rich={rich} measured={measured} />
}
