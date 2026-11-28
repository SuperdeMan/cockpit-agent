import { createElement } from 'react'
import { act, create, type ReactTestRenderer } from 'react-test-renderer'
import type { Msg } from '@shared/types.ts'

let mockDev = true
let mockCount: string | undefined
let mockMessages: Msg[] = []
jest.mock('expo-router', () => ({ useLocalSearchParams: () => ({ count: mockCount }), router: { setParams: jest.fn() } }))
jest.mock('@/core/diagnostics', () => ({ developmentDiagnosticsEnabled: () => mockDev }))
jest.mock('@shopify/flash-list', () => ({
  FlashList: ({ data }: { data: Msg[] }) => { mockMessages = data; return null },
}))
jest.mock('react-native-reanimated', () => require('./support/reanimatedMock'))

import ChatBenchmarkScreen from '@/app/chat-benchmark'
import { Pill } from '@/ui/Pill'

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
  mockMessages = []
  let tree: ReactTestRenderer | undefined
  act(() => { tree = create(createElement(ChatBenchmarkScreen)) })
  expect(mockMessages).toHaveLength(0)
  expect(tree!.root.findAllByProps({ testID: 'diagnostics-unavailable' }).length).toBeGreaterThan(0)
  act(() => tree?.unmount())
})
