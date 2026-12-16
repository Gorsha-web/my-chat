<script setup lang="ts">
import { ref } from 'vue'

const username = ref('')
const isJoined = ref(false)
const newMessage = ref('')
const messages = ref<{ user: string; text: string }[]>([])
let ws: WebSocket | null = null

function joinChat() {
  if (!username.value.trim()) return
  ws = new WebSocket(`ws://127.0.0.1:8000/ws/${encodeURIComponent(username.value.trim())}`)
  ws.onmessage = (event) => {
    messages.value.push(JSON.parse(event.data))
  }
  ws.onclose = () => {
    isJoined.value = false
  }
  isJoined.value = true
}

function sendMessage() {
  if (!newMessage.value.trim() || !ws) return
  ws.send(newMessage.value)
  newMessage.value = ''
}
</script>

<template>
  <UApp>
    <div class="min-h-screen flex items-center justify-center p-4 bg-gray-50 dark:bg-gray-950">
      <UCard class="w-full max-w-lg shadow-lg">
        <template #header>
          <div class="flex items-center justify-between">
            <h1 class="text-lg font-bold">Многопользовательский чат</h1>
            <UBadge v-if="isJoined" color="success" variant="subtle">{{ username }}</UBadge>
          </div>
        </template>

        <div v-if="!isJoined" class="space-y-4">
          <UInput v-model="username" placeholder="Введите ваше имя..." size="lg" @keyup.enter="joinChat" />
          <UButton block size="lg" @click="joinChat">Войти в чат</UButton>
        </div>

        <div v-else class="space-y-4">
          <div class="h-80 overflow-y-auto space-y-2 p-3 rounded-lg border border-gray-200 dark:border-gray-800">
            <div v-for="(msg, i) in messages" :key="i" class="text-sm">
              <span class="font-semibold text-primary">{{ msg.user }}: </span>
              <span>{{ msg.text }}</span>
            </div>
          </div>

          <div class="flex gap-2">
            <UInput v-model="newMessage" placeholder="Напишите сообщение..." class="flex-1" @keyup.enter="sendMessage" />
            <UButton icon="i-lucide-send" @click="sendMessage">Отправить</UButton>
          </div>
        </div>
      </UCard>
    </div>
  </UApp>
</template>
