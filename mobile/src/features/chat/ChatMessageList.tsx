import { FlashList, type FlashListProps, type FlashListRef } from '@shopify/flash-list'
import type { Ref } from 'react'
import { Text, View } from 'react-native'
import type { Msg } from '@shared/types.ts'
import { STICK_TO_BOTTOM_THRESHOLD } from '../../core/session/history'
import type { FontScalePref } from '../../core/settings/store'
import { CHAT_COLUMN_MAX_WIDTH } from '../../ui/layout/sizeClass'
import type { Palette } from '../../ui/theme'
import { textStyle } from '../../ui/tokens'
import { MessageBubble, type BubbleProps } from './MessageBubble'

type ListProps = Pick<FlashListProps<Msg>,
  'data' | 'onScroll' | 'onContentSizeChange' | 'onViewableItemsChanged' | 'viewabilityConfig' | 'extraData' | 'onCommitLayoutEffect'>
type Props = ListProps & {
  listRef?: Ref<FlashListRef<Msg>>
  p: Palette
  fontScale: FontScalePref
  singleColumn: boolean
  dividers?: Record<string, string>
  bubbleProps(item: Msg): Omit<BubbleProps, 'p' | 'msg' | 'fontScale' | 'latestCard'>
}

export function ChatMessageList({ listRef, p, fontScale, singleColumn, dividers, bubbleProps, data, ...list }: Props) {
  const lastId = data?.[data.length - 1]?.id
  return (
    <FlashList
      {...list}
      data={data}
      ref={listRef}
      maintainVisibleContentPosition={{ autoscrollToBottomThreshold: STICK_TO_BOTTOM_THRESHOLD, startRenderingFromBottom: true }}
      scrollEventThrottle={100}
      keyExtractor={(item) => item.id}
      contentContainerStyle={{ paddingVertical: 10 }}
      renderItem={({ item }) => (
        <View style={[
          { paddingHorizontal: 16 },
          singleColumn ? { width: '100%', maxWidth: CHAT_COLUMN_MAX_WIDTH + 32, alignSelf: 'center' } : null,
        ]}>
          {dividers?.[item.id] ? (
            <Text testID="time-divider" style={[textStyle('caption', fontScale), { color: p.fg3, textAlign: 'center', paddingVertical: 8 }]}>
              {dividers[item.id]}
            </Text>
          ) : null}
          <MessageBubble p={p} msg={item} fontScale={fontScale} latestCard={!!item.uiCard && item.id === lastId} {...bubbleProps(item)} />
        </View>
      )}
    />
  )
}
