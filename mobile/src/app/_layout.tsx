import { activateKeepAwakeAsync, deactivateKeepAwake } from 'expo-keep-awake'
import { Stack, useNavigationContainerRef } from 'expo-router'
import { GestureHandlerRootView } from 'react-native-gesture-handler'
import { useEffect } from 'react'
import { StatusBar } from 'react-native'
import { useStore } from 'zustand'

import { hydrateSettings, settingsStore } from '@/core/settings/store'
import { AssistantProvider } from '@/features/assistant/AssistantProvider'
import { AssistantFrame, AssistantSurface, CrossPageVoiceLayer } from '@/features/assistant/AssistantSurface'
import { registerNavigatorProbe } from '@/core/nav/navReady'
import { installAudioFocusHandlers } from '@/core/voice/audioFocus'
import { usePalette } from '@/ui/theme'
import { textStyle } from '@/ui/tokens'

/** 常亮标签：固定一个，避免「按组件实例发标签」时漏 deactivate 导致锁泄漏 */
const KEEP_AWAKE_TAG = 'xiaozhou-companion'

/** 栈锚定对话页：深链冷启动（桌面快捷方式「车况」、`xiaozhou://settings`、进程被杀后从最近任务恢复时系统重放的
 *  启动 intent）原来只建目的地这一屏 ⇒ 设置 / 车况 / 地图没有返回键，系统返回直接退出 App（泓舟 10-04 真机反馈）。
 *  anchor = index：冷启动到任何一屏都把对话页垫在下面，返回键与系统返回都回到对话页 */
export const unstable_settings = { anchor: 'index' }

export default function RootLayout() {
  const { settings } = useStore(settingsStore)
  const p = usePalette(settings)
  // 运行期深链要等根导航器就绪才发命令式导航（`core/nav/navReady`）：判据是导航容器自己的 isReady，在这里登记
  const navRef = useNavigationContainerRef()
  useEffect(() => registerNavigatorProbe(() => navRef.isReady()), [navRef])
  useEffect(() => {
    void hydrateSettings() // 根布局水合一次：任何入口路由（含直进设置页）都拿到持久化设置
    installAudioFocusHandlers() // M2-4：来电/闹钟/拔耳机时停播报（幂等，原生模块缺席则 no-op）
  }, [])
  // 常亮开关（M3-4）：挂在根布局＝跨全部路由生效。开关关掉/组件卸载都要 deactivate，
  // 否则设置里关了、屏幕还是不睡——这类「关不掉」比「开不了」更难被发现。
  useEffect(() => {
    if (!settings.keepAwake) return
    void activateKeepAwakeAsync(KEEP_AWAKE_TAG).catch(() => {})
    return () => {
      void deactivateKeepAwake(KEEP_AWAKE_TAG).catch(() => {})
    }
  }, [settings.keepAwake])
  return (
    // RNGH 的 `GestureDetector`（B2 语音层下拉收起）在 Android 上必须在这个根容器之内，
    // 而 expo-router 不包根、App 此前也没有任何 RNGH 手势 ⇒ B2 T3 在这里补上（零依赖、不重建）
    <GestureHandlerRootView style={{ flex: 1 }}>
      {/* 状态栏图标跟 App 主题走，不跟系统（app.config 的 userInterfaceStyle=automatic 只认系统）：
          系统深色而 App 选浅色时，白色图标压在浅底上读不出（v3 P2 真机浅色轮） */}
      <StatusBar barStyle={p.dark ? 'light-content' : 'dark-content'} />
      <AssistantProvider>
      <AssistantFrame>
      <CrossPageVoiceLayer>
      <Stack
      screenOptions={{
        // 次级顶栏（v3 D9，Figma TopAppBar/Kind=Secondary）：返回 + 标题 titleM，底色 = 页面底、不画阴影线
        headerStyle: { backgroundColor: p.bg },
        headerTintColor: p.fg1,
        headerTitleStyle: { fontSize: textStyle('titleM', settings.fontScale).fontSize, fontWeight: '500' },
        headerShadowVisible: false,
        contentStyle: { backgroundColor: p.bg },
      }}
    >
      <Stack.Screen name="index" options={{ headerShown: false }} />
      <Stack.Screen name="onboarding" options={{ title: '连接服务器' }} />
      <Stack.Screen name="settings" options={{ title: '设置' }} />
      <Stack.Screen name="vehicle" options={{ title: '车辆' }} />
      {/* B5-8：xiaozhou://voice 的落点，只做一次 Redirect 回对话页（不显示自己） */}
      <Stack.Screen name="voice" options={{ headerShown: false }} />
      <Stack.Screen name="debug" options={{ title: '调试 · 主链帧' }} />
      <Stack.Screen name="voice-spike" options={{ title: '调试 · 语音 spike' }} />
      {/* 打磨批 B（评审 D1 / D2）：这些页只从「开发者选项」进；标题去掉内部代号 */}
      <Stack.Screen name="card-gallery" options={{ title: '卡片画廊' }} />
      <Stack.Screen name="chat-benchmark" options={{ title: '长对话压测' }} />
      <Stack.Screen name="state-gallery" options={{ title: '状态画廊' }} />
      <Stack.Screen name="presence-trail" options={{ title: '在场轨迹' }} />
      <Stack.Screen name="capture-status" options={{ title: '采集状态（JSON）' }} />
      <Stack.Screen name="native-spike" options={{ title: '原生状态' }} />
      <Stack.Screen name="blur-spike" options={{ title: '材质对照' }} />
      <Stack.Screen name="map" options={{ title: '地图' }} />
      </Stack>
      </CrossPageVoiceLayer>
      {/* AR04 第十五节：提醒出口与支持页承诺面同住这一个占布局空间的宿主；浮动在场住在上面的覆盖域里 */}
      <AssistantSurface />
      </AssistantFrame>
      </AssistantProvider>
    </GestureHandlerRootView>
  )
}
