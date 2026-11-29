// mobile/src/features/chat/useRevealedText.ts
// 回答文字匀速上屏的 hook（判据在 core/session/streamReveal.ts，这里只驱动节拍）。
//
// 用法：`const shown = useRevealedText(msg.id, msg.text, msg.role === 'assistant')`，把 `shown` 交给 Text 渲染。规则：
//  · 挂载时直接显示当前全文（历史恢复、列表复用、层升起时已流出的部分不重放）；
//  · 挂载后文本**延长**就按节拍追：逐片流式的增量、只在 final 里到达的整段、executor 整步话术、错误文案都一样——
//    速度由 streamReveal 定（跟到达速率走、落后不超过 1.2s、40–400 字/s），成批到达的流被摊平、整段到达是「扫出来」；追平即停，没有常驻定时器；
//  · 文本被整段替换（final 剥 markdown）、换了消息 id（列表复用）⇒ 直接显示真实文本；
//  · 不看 reduce-motion：这不是循环动效，它替代的那种「一段一段蹦」对动效敏感的人更糟。
// 有积压时在显示帧上检查 33ms 节拍。新 delta 只更新目标文本，追平或卸载时撤销下一帧。
import { useEffect, useRef, useState } from 'react'

import { REVEAL_TICK_MS, revealAdvance, revealInit, type RevealState } from '@/core/session/streamReveal'

interface Keyed {
  key: string
  reveal: RevealState
}

export function useRevealedText(key: string, text: string, enabled = true): string {
  const [state, setState] = useState<Keyed>(() => ({ key, reveal: revealInit(text) }))
  const textRef = useRef(text)
  useEffect(() => {
    textRef.current = text
  }, [text])
  const sameKey = state.key === key
  const shown = sameKey ? state.reveal.shown : text
  const pace = enabled && sameKey && text.startsWith(shown) && shown.length < text.length
  const display = pace ? shown : text
  // 渲染期对齐状态（React adjusting-state 形态，VoiceSheet 的 openSeen 同款）：不追的场合让 shown 与真实文本一致
  if (!sameKey || (!pace && shown !== text)) setState({ key, reveal: revealInit(text) })
  useEffect(() => {
    if (!pace) return
    let last = performance.now()
    let next = last + REVEAL_TICK_MS
    let frame: number
    const draw = () => {
      frame = requestAnimationFrame(draw)
      const now = performance.now()
      // 允许 1ms 的刷新时钟舍入，避免刚好错过两个 60Hz 刷新周期时多等一帧。
      if (now < next - 1) return
      const dt = now - last
      last = now
      next = Math.max(next + REVEAL_TICK_MS, now + 1)
      setState((prev) => (prev.key === key ? { key, reveal: revealAdvance(prev.reveal, textRef.current, dt, now) } : prev))
    }
    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [pace, key])
  return display
}
