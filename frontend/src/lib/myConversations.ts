// Demo mode: the server only lists conversations whose ids the browser sends back,
// so each visitor keeps the ids of the chats they started.
const KEY = 'rag.myConversations'

export const myConversations = {
  get: (): string[] => JSON.parse(localStorage.getItem(KEY) ?? '[]'),
  add(id: string) {
    const ids = myConversations.get()
    if (!ids.includes(id)) localStorage.setItem(KEY, JSON.stringify([id, ...ids].slice(0, 200)))
  },
  remove(id: string) {
    localStorage.setItem(KEY, JSON.stringify(myConversations.get().filter((x) => x !== id)))
  },
}
