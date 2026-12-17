// RUCHECK probe: logs real I18n.get() values from the running client.
// Runs at ClientEvents.init (startup scripts), then dumps repeatedly from
// a delayed thread so later dumps happen after the initial resource reload.
const $I18n = Java.loadClass('net.minecraft.client.resources.language.I18n')
const $Minecraft = Java.loadClass('net.minecraft.client.Minecraft')

const KEYS = [
  'ftbquests.chapter.welcome.quest6.title',
  'ftbquests.chapter.welcome.quest6.subtitle',
  'ftbquests.chapter.welcome.quest6.description1',
  'ftbquests.chapter.welcome.quest1.title',
  'ftbquests.chapter.functional_storage.quest1.description1',
  'ftbquests.chapter.functional_storage.quest25.subtitle',
  'ftbquests.chapter.functional_storage.quest25.description3',
  'ftbquests.chapter.flux_networks.quest1.description1',
  'ftbquests.chapter.endgame.quest5.description1',
  'ftbquests.chapter.woot.quest67.description1',
  'ftbquests.chapter.woot.quest67.task_7E84E8CA3F42D399.title',
  'ftbquests.chapter.woot.quest66.description1'
]

function dump(tag) {
  try {
    const mc = $Minecraft.getInstance()
    KEYS.forEach(k => console.log('RUCHECK|' + tag + '|' + k + '|' + $I18n.get(k)))
    console.log('RUCHECK|' + tag + '|__packs__|' + mc.getResourcePackRepository().getSelectedIds().toString())
    console.log('RUCHECK|' + tag + '|__lang__|' + mc.getLanguageManager().getSelected())
  } catch (e) {
    console.log('RUCHECK|ERR|' + tag + '|' + e)
  }
}

ClientEvents.init(event => {
  console.log('RUCHECK|init|__start__|1')
  dump('init')
  try {
    const Thread = Java.loadClass('java.lang.Thread')
    new Thread(() => {
      for (let i = 0; i < 8; i++) {
        Thread.sleep(12000)
        try {
          $Minecraft.getInstance().execute(() => dump('t' + i))
        } catch (e) {
          console.log('RUCHECK|ERR|thread-exec|t' + i + '|' + e)
        }
      }
    }).start()
    console.log('RUCHECK|init|__thread__|started')
  } catch (e) {
    console.log('RUCHECK|ERR|thread-start|' + e)
  }
})
