import type { Msg, UiCard } from '@shared/types.ts'
import { percentileNearestRank } from '@/core/obs/latencyStats'

export const ANSWER = '沿途有两处停车场。第一处在路口右侧，第二处靠近入口。'
export const STREAM = ANSWER.repeat(12)
const LONG_ANSWER = [
  '周末阅读活动在公园的两个区域举行。入口旁的长廊比较安静，适合从头读完一章；靠近草地的座位光线充足，适合短时间浏览图册和做笔记。出发前可把两处地点记在纸上，按照自己想读的内容选择座位。',
  '图书室的书按照主题排列。想找到一本适合慢慢读的书，可以先看目录，再读一段自己感兴趣的章节。遇到暂时看不懂的地方，先记下页码，等读完这一节再回来查阅，比频繁停下来更容易记住前后文。',
  '如果几个人一起阅读，每人可以先挑出一句印象深刻的话，再说说为什么选它。先让每个人讲完，再比较大家留意到的细节。这份记录把不同意见并排放在一起，也让下一次讨论有一个具体的起点。',
  '离开之前，把书签放回读到的位置，把借用的坐垫送回入口。若下次还想继续读，可在自己的阅读笔记写下书名、作者和下一章的标题。这些安排都是本地压测用的合成内容。',
].join('\n\n')

// All leaves are local text. The first visible branch exercises CardGroup recursively even while folded.
const CARD: UiCard = {
  type: 'card_group',
  items: [
    { type: 'card_group', items: [
      { type: 'weather', city: '示例公园', text: '多云', temp: '23', feels_like: '23',
        humidity: '55', wind_dir: '东', wind_scale: '2', update_time: '14:00' },
      { type: 'manual', source_type: 'mock', chunks: [{ content: '阅读区的座位在长廊内。' }] },
    ] },
    { type: 'reminder_list', view: 'day', date_label: '本地样本', items: [] },
  ],
}

export function transcript(count: number, rich = false): Msg[] {
  return Array.from({ length: count }, (_, i) => {
    const round = Math.floor(i / 2) + 1
    if (i % 2 === 0) return { id: `sample-${i + 1}`, role: 'user', text: `第 ${round} 轮，目的地附近有停车场吗？` }
    return {
      id: `sample-${i + 1}`, role: 'assistant',
      text: rich && round % 3 === 0 ? LONG_ANSWER : ANSWER.repeat(1 + i % 4),
      ...(rich && round % 5 === 0 ? { uiCard: CARD } : {}),
    }
  })
}

export const SAMPLE_INTERVAL_MS = 100
export const SAMPLE_LIMIT_MS = 90_000
const roundMs = (time: number) => Math.round(time * 10) / 10

/** Read only from a mounted benchmark. Sampling and list commits never trigger a render. */
export class ChatBenchmarkMeter {
  private sampling = false
  private startAt = 0
  private lastAt = 0
  private delays: number[] = []
  private commits = 0

  start(now: number) {
    this.startAt = this.lastAt = now
    this.delays = []
    this.commits = 0
    this.sampling = true
  }

  readonly onListCommit = () => { if (this.sampling) this.commits++ }

  tick(now: number) {
    if (!this.sampling) return false
    this.delays.push(Math.max(0, now - this.lastAt - SAMPLE_INTERVAL_MS))
    this.lastAt = now
    return now - this.startAt >= SAMPLE_LIMIT_MS
  }

  finish(now: number) {
    this.sampling = false
    const p95 = percentileNearestRank(this.delays, .95)
    return {
      window_ms: roundMs(now - this.startAt), interval_ms: SAMPLE_INTERVAL_MS,
      ticks: this.delays.length, js_lag_p95_ms: p95 === null ? null : roundMs(p95),
      js_lag_max_ms: this.delays.length ? roundMs(Math.max(...this.delays)) : null,
      last_tick_age_ms: roundMs(now - this.lastAt), list_layout_commits: this.commits,
    }
  }
}
