import { createElement } from 'react'
import { act, create, type ReactTestRenderer } from 'react-test-renderer'
import type { Msg } from '@shared/types.ts'
import { ChatBenchmarkMeter } from '@/features/chat/benchmarkWorkload'

let mockDev = true
let mockCount: string | undefined
let mockProfile: string | undefined
let mockMetrics: string | undefined
let mockMessages: Msg[] = []
let mockCommit: (() => void) | undefined
jest.mock('expo-router', () => ({
  useLocalSearchParams: () => ({ count: mockCount, profile: mockProfile, metrics: mockMetrics }),
  useFocusEffect: (fn: () => () => void) => require('react').useEffect(fn, [fn]),
  router: { setParams: jest.fn() },
}))
jest.mock('@/core/diagnostics', () => ({ developmentDiagnosticsEnabled: () => mockDev }))
jest.mock('@shopify/flash-list', () => ({
  FlashList: ({ data, onCommitLayoutEffect }: { data: Msg[]; onCommitLayoutEffect?: () => void }) => {
    mockMessages = data; mockCommit = onCommitLayoutEffect; return null
  },
}))
jest.mock('react-native-reanimated', () => require('./support/reanimatedMock'))

import ChatBenchmarkScreen from '@/app/chat-benchmark'
import { Pill } from '@/ui/Pill'

beforeEach(() => { mockCount = mockProfile = mockMetrics = undefined; mockCommit = undefined; mockDev = true })

it('streams into the existing last row of the shared list and cancels when switching workload', () => {
  jest.useFakeTimers()
  let tree: ReactTestRenderer | undefined
  try {
    mockDev = true
    mockCount = undefined
    act(() => { tree = create(createElement(ChatBenchmarkScreen)) })
    expect(mockMessages).toHaveLength(500)
    const first = mockMessages[0]
    const last = mockMessages[499]
    const play = tree!.root.findAllByType(Pill).find((p) => p.props.testID === 'benchmark-stream')!
    act(() => play.props.onPress())
    act(() => { jest.advanceTimersByTime(64) })
    expect(mockMessages[0]).toBe(first)
    expect(mockMessages[499]).toMatchObject({ id: last.id, role: 'assistant', streaming: true })
    expect(mockMessages[499].text).toHaveLength(6)
    mockCount = '50'
    act(() => tree!.update(createElement(ChatBenchmarkScreen)))
    expect(mockMessages).toHaveLength(50)
    expect(mockMessages[49].streaming).toBeUndefined()
  } finally {
    act(() => tree?.unmount())
    jest.useRealTimers()
  }
})

it('does not mount the workload through a production deep link', () => {
  mockDev = false
  mockProfile = 'rich'
  mockMetrics = '1'
  mockMessages = []
  let tree: ReactTestRenderer | undefined
  act(() => { tree = create(createElement(ChatBenchmarkScreen)) })
  expect(mockMessages).toHaveLength(0)
  expect(mockCommit).toBeUndefined()
  expect(tree!.root.findAllByProps({ testID: 'diagnostics-unavailable' }).length).toBeGreaterThan(0)
  act(() => tree?.unmount())
})

it('renders the rich workload with 500 messages and reads the actual list commit callback', () => {
  jest.useFakeTimers()
  mockProfile = 'rich'
  mockMetrics = '1'
  let tree: ReactTestRenderer | undefined
  try {
    act(() => { tree = create(createElement(ChatBenchmarkScreen)) })
    expect(mockMessages).toHaveLength(500)
    expect(mockMessages.filter((m) => m.text.length >= 300)).toHaveLength(83)
    expect(mockMessages.filter((m) => m.uiCard?.type === 'card_group')).toHaveLength(50)
    expect(mockMessages[499].uiCard).toMatchObject({ type: 'card_group', items: [{ type: 'card_group' }, { type: 'reminder_list' }] })
    const measure = () => tree!.root.findAllByType(Pill).find((p) => p.props.testID === 'benchmark-measure')!
    act(() => measure().props.onPress())
    act(() => { mockCommit!(); mockCommit!(); jest.advanceTimersByTime(320) })
    act(() => measure().props.onPress())
    const metric = tree!.root.findAllByProps({ testID: 'benchmark-metrics' })[0]
    expect(JSON.parse(metric.props.children)).toMatchObject({ ended_by: 'stop', ticks: 3, list_layout_commits: 2 })
  } finally {
    act(() => tree?.unmount())
    jest.useRealTimers()
  }
})

it('reports lateness against the JS timer period and distinguishes an empty window', () => {
  const meter = new ChatBenchmarkMeter()
  meter.onListCommit()
  meter.start(1000)
  expect(meter.finish(1020)).toMatchObject({ ticks: 0, js_lag_p95_ms: null, list_layout_commits: 0 })
  meter.start(2000)
  meter.tick(2100); meter.tick(2225); meter.onListCommit()
  expect(meter.finish(2230)).toMatchObject({ ticks: 2, js_lag_p95_ms: 25, js_lag_max_ms: 25, last_tick_age_ms: 5, list_layout_commits: 1 })
})
