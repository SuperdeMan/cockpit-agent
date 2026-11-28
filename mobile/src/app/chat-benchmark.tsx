import { router, useLocalSearchParams } from 'expo-router'
import { useEffect, useMemo, useState } from 'react'
import { Text, View } from 'react-native'
import { useStore } from 'zustand'
import type { Msg } from '@shared/types.ts'
import { developmentDiagnosticsEnabled } from '@/core/diagnostics'
import { settingsStore } from '@/core/settings/store'
import { ChatMessageList } from '@/features/chat/ChatMessageList'
import { Pill } from '@/ui/Pill'
import { usePalette } from '@/ui/theme'

const ANSWER = '沿途有两处停车场。第一处在路口右侧，第二处靠近入口。'
const STREAM = ANSWER.repeat(12)
const silent = () => {}

function transcript(count: number): Msg[] {
  return Array.from({ length: count }, (_, i) => ({
    id: `sample-${i + 1}`,
    role: i % 2 === 0 ? 'user' : 'assistant',
    text: i % 2 === 0 ? `第 ${i / 2 + 1} 轮，目的地附近有停车场吗？` : ANSWER.repeat(1 + i % 4),
  }))
}

function Benchmark({ count }: { count: number }) {
  const { settings } = useStore(settingsStore)
  const p = usePalette(settings)
  const history = useMemo(() => transcript(count), [count])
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
      <ChatMessageList data={messages} p={p} fontScale={settings.fontScale} singleColumn
        bubbleProps={() => ({ loops: false, driving: false, onSend: silent })} />
    </View>
  )
}

export default function ChatBenchmarkScreen() {
  const { count } = useLocalSearchParams<{ count?: string }>()
  if (!developmentDiagnosticsEnabled()) return <Text testID="diagnostics-unavailable">此入口仅在开发包开放。</Text>
  const size = count === '50' ? 50 : 500
  return <Benchmark key={size} count={size} />
}
