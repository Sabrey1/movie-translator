<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'

const apiBase = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000'
const activeView = ref('Overview')
const filesInput = ref(null)
const isDragging = ref(false)
const isUploading = ref(false)
const uploadProgress = ref(0)
const notice = ref('')
const apiOnline = ref(false)
const aiProvider = ref('local')
const jobs = ref([])
let jobsPollTimer
let jobsLoadPending = false
const selectedJob = ref(null)
const editorSegments = ref([])
const videoPlayer = ref(null)
const playerTime = ref(0)
const savingSubtitles = ref(false)
const testVoiceText = ref('សួស្តី! សូមសាកល្បងសំឡេងភាសាខ្មែរ។')
const testVoiceChoice = ref('girl')
const isSpeakingTestVoice = ref(false)
const testVoiceError = ref('')
const testVoiceAudioUrl = ref('')
const currentSubtitle = computed(() => editorSegments.value.find((segment) => playerTime.value >= Number(segment.start) && playerTime.value <= Number(segment.end) && segment.khmer.trim()))
const previewUrl = computed(() => selectedJob.value ? `${apiBase}/api/jobs/${selectedJob.value.id}/video` : '')
const pageDescription = computed(() => ({
  'My projects': 'Your uploaded movies and translation projects.',
  'Subtitle editor': 'Prepare and review translated dialogue.',
  'Voice studio': 'Explore Khmer dubbing for your stories.',
  'Test Khmer voice': 'Type Khmer text and listen to the voice before dubbing a movie.',
  Settings: 'Manage your local translation workspace.',
}[activeView.value] || 'Your translation workspace.'))
const navItems = [
  { label: 'Overview', icon: 'grid' },
  { label: 'My projects', icon: 'film' },
  { label: 'Subtitle editor', icon: 'captions' },
  { label: 'Voice studio', icon: 'wave' },
  { label: 'Test Khmer voice', icon: 'wave' },
]
const completedJobs = computed(() => jobs.value.filter((job) => job.status === 'completed').length)

async function checkApi() {
  try {
    const response = await fetch(`${apiBase}/api/health`)
    apiOnline.value = response.ok
    if (response.ok) aiProvider.value = (await response.json()).ai_provider || 'openai'
  } catch {
    apiOnline.value = false
  }
}

async function loadJobs() {
  if (jobsLoadPending) return
  jobsLoadPending = true
  try {
    const response = await fetch(`${apiBase}/api/jobs`)
    if (response.ok) {
      jobs.value = await response.json()
      if (selectedJob.value) selectedJob.value = jobs.value.find((job) => job.id === selectedJob.value.id) || null
      if (jobs.value.some((job) => job.status === 'processing' || job.dub_status === 'processing')) {
        clearTimeout(jobsPollTimer)
        jobsPollTimer = setTimeout(loadJobs, 1600)
      } else clearTimeout(jobsPollTimer)
    }
  } catch {
    // The workspace stays useful as a UI preview when the local API is not running.
  } finally {
    jobsLoadPending = false
  }
}

function openPicker() { filesInput.value?.click() }

async function uploadFiles(fileList) {
  const files = Array.from(fileList || [])
  if (!files.length) return
  const invalid = files.find((file) => !/\.(mp4|mkv|mov)$/i.test(file.name))
  if (invalid) { notice.value = `${invalid.name} is not an MP4, MKV, or MOV file.`; return }
  const tooLarge = files.find((file) => file.size > 2 * 1024 * 1024 * 1024)
  if (tooLarge) { notice.value = `${tooLarge.name} is larger than the 2 GB upload limit.`; return }
  if (!apiOnline.value) { notice.value = 'Start the FastAPI server to upload a movie. Your files stay on this device.'; return }
  notice.value = ''
  isUploading.value = true
  uploadProgress.value = 0
  for (const file of files) {
    const form = new FormData()
    form.append('file', file)
    try {
      await new Promise((resolve, reject) => {
        const request = new XMLHttpRequest()
        request.open('POST', `${apiBase}/api/upload`)
        request.upload.onprogress = (event) => {
          if (event.lengthComputable) uploadProgress.value = Math.round((event.loaded / event.total) * 100)
        }
        request.onload = () => {
          if (request.status >= 200 && request.status < 300) resolve()
          else reject(new Error(JSON.parse(request.responseText || '{}').detail || 'Upload failed.'))
        }
        request.onerror = () => reject(new Error('Could not connect to the upload service.'))
        request.send(form)
      })
    } catch (error) { notice.value = error.message; break }
  }
  isUploading.value = false
  await loadJobs()
  if (!notice.value) notice.value = 'Upload complete. Your movie is ready for transcription.'
}

async function removeJob(job) {
  try {
    const response = await fetch(`${apiBase}/api/jobs/${job.id}`, { method: 'DELETE' })
    if (!response.ok) throw new Error('Could not remove this project.')
    jobs.value = jobs.value.filter((item) => item.id !== job.id)
    notice.value = 'Project and temporary files removed.'
  } catch (error) { notice.value = error.message }
}

async function openEditor(job) {
  selectedJob.value = job
  activeView.value = 'Subtitle editor'
  editorSegments.value = []
  try {
    const response = await fetch(`${apiBase}/api/subtitles/${job.id}`)
    if (!response.ok) throw new Error('Could not load subtitle edits.')
    editorSegments.value = (await response.json()).segments
  } catch (error) { notice.value = error.message }
}

async function startTranslation(job) {
  if (!apiOnline.value) { notice.value = 'Start the FastAPI server before translating this movie.'; return }
  try {
    const response = await fetch(`${apiBase}/api/translate/${job.id}`, { method: 'POST' })
    const result = await response.json()
    if (!response.ok) throw new Error(result.detail || 'Could not start translation.')
    notice.value = result.status === 'completed' ? 'This movie has already been translated.' : 'Translation started. You can follow its progress in My projects.'
    await loadJobs()
  } catch (error) { notice.value = error.message }
}

async function startDubbing(job) {
  if (!apiOnline.value) { notice.value = 'Start the FastAPI server before creating Khmer speech.'; return }
  try {
    const response = await fetch(`${apiBase}/api/dub/${job.id}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ voice: testVoiceChoice.value }),
    })
    const result = await response.json()
    if (!response.ok) throw new Error(result.detail || 'Could not start Khmer voice generation.')
    notice.value = 'Generating Khmer speech and rendering your dubbed movie.'
    await loadJobs()
  } catch (error) { notice.value = error.message }
}

async function speakTestVoice() {
  const text = testVoiceText.value.trim()
  if (!text) { testVoiceError.value = 'Enter Khmer text to hear the voice.'; return }
  if (!apiOnline.value) { testVoiceError.value = 'Start the FastAPI server to test the Khmer voice.'; return }
  isSpeakingTestVoice.value = true
  testVoiceError.value = ''
  try {
    const response = await fetch(`${apiBase}/api/voice-preview`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, voice: testVoiceChoice.value }),
    })
    if (!response.ok) {
      const result = await response.json().catch(() => ({}))
      throw new Error(result.detail || 'Could not generate the Khmer voice preview.')
    }
    if (testVoiceAudioUrl.value) URL.revokeObjectURL(testVoiceAudioUrl.value)
    testVoiceAudioUrl.value = URL.createObjectURL(await response.blob())
    await nextTick()
    document.querySelector('#khmer-voice-test-audio')?.play().catch(() => {})
  } catch (error) {
    testVoiceError.value = error.message
  } finally {
    isSpeakingTestVoice.value = false
  }
}

function dubbedVideoUrl(job) { return `${apiBase}/api/jobs/${job.id}/dubbed-video` }

function downloadDubbed(job) {
  const anchor = document.createElement('a')
  anchor.href = dubbedVideoUrl(job)
  anchor.download = `${job.filename.replace(/\.[^.]+$/, '')}-khmer-dubbed.mp4`
  anchor.click()
}

function addSegment() {
  const start = Number((playerTime.value || 0).toFixed(2))
  editorSegments.value.push({ id: crypto.randomUUID(), start, end: Number((start + 3).toFixed(2)), chinese: '', khmer: '' })
  editorSegments.value.sort((a, b) => Number(a.start) - Number(b.start))
}

async function saveSubtitles() {
  if (!selectedJob.value) return
  savingSubtitles.value = true
  try {
    const response = await fetch(`${apiBase}/api/subtitles/${selectedJob.value.id}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ segments: editorSegments.value }),
    })
    const result = await response.json()
    if (!response.ok) throw new Error(result.detail || 'Could not save subtitles.')
    editorSegments.value = result.segments
    notice.value = 'Subtitle edits saved.'
    await loadJobs()
  } catch (error) { notice.value = error.message }
  finally { savingSubtitles.value = false }
}

function timecode(seconds, separator = ',') {
  const total = Math.max(0, Math.round(Number(seconds) * 1000))
  const hours = Math.floor(total / 3600000)
  const minutes = Math.floor((total % 3600000) / 60000)
  const secs = Math.floor((total % 60000) / 1000)
  const millis = total % 1000
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}${separator}${String(millis).padStart(3, '0')}`
}

function exportSrt() {
  const content = editorSegments.value.filter((segment) => segment.khmer.trim()).map((segment, index) => `${index + 1}\n${timecode(segment.start)} --> ${timecode(segment.end)}\n${segment.khmer.trim()}`).join('\n\n')
  if (!content) { notice.value = 'Add at least one Khmer subtitle before exporting.'; return }
  const url = URL.createObjectURL(new Blob([`\uFEFF${content}\n`], { type: 'text/plain;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${selectedJob.value.filename.replace(/\.[^.]+$/, '')}-km.srt`
  anchor.click()
  URL.revokeObjectURL(url)
}

function formatSize(bytes) {
  if (!bytes) return '—'
  return bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(1)} GB` : `${(bytes / 1024 ** 2).toFixed(0)} MB`
}
function formatDate(value) {
  return new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric' }).format(new Date(value))
}
function icon(name) {
  return { grid: '▦', film: '▣', captions: '▤', wave: '⌁', settings: '⚙', plus: '+', arrow: '↗' }[name] || '•'
}

onMounted(() => { checkApi(); loadJobs() })
onUnmounted(() => {
  clearTimeout(jobsPollTimer)
  if (testVoiceAudioUrl.value) URL.revokeObjectURL(testVoiceAudioUrl.value)
})
</script>

<template>
  <div class="app-shell" @dragenter.prevent="isDragging = true">
    <aside class="sidebar">
      <a class="brand" href="#" @click.prevent="activeView = 'Overview'">
        <span class="brand-mark"><span></span><span></span><span></span></span>
        <span class="brand-name">sabay<span>studio</span></span>
      </a>

      <div class="workspace-switcher">
        <div class="workspace-avatar">S</div>
        <div class="workspace-copy"><strong>Studio workspace</strong><small>Free plan</small></div>
        <span class="chevron">⌄</span>
      </div>

      <div class="nav-label">WORKSPACE</div>
      <nav class="main-nav" aria-label="Main navigation">
        <button v-for="item in navItems" :key="item.label" :class="['nav-item', { active: activeView === item.label }]" @click="activeView = item.label">
          <span class="nav-icon">{{ icon(item.icon) }}</span>{{ item.label }}
          <span v-if="item.label === 'My projects' && jobs.length" class="nav-count">{{ jobs.length }}</span>
        </button>
      </nav>

      <div class="nav-label tools-label">YOUR TOOLS</div>
      <button class="nav-item" @click="activeView = 'Settings'"><span class="nav-icon">{{ icon('settings') }}</span>Settings</button>

      <div class="sidebar-bottom">
        <div class="help-card"><div class="help-icon">✦</div><strong>New to Sabay?</strong><p>Learn how to turn your first film into Khmer.</p><button @click="notice = 'Quick start: upload a movie, then transcribe and translate its dialogue.'">View quick start <span>↗</span></button></div>
        <div class="profile"><div class="profile-avatar">ST</div><div class="profile-copy"><strong>Studio team</strong><small>Local workspace</small></div><span class="more">···</span></div>
      </div>
    </aside>

    <main class="main-content">
      <header class="topbar">
        <div class="breadcrumbs"><span>Workspace</span><span class="slash">/</span><strong>{{ activeView }}</strong></div>
        <div class="top-actions"><select v-model="activeView" class="mobile-nav" aria-label="Choose workspace page"><option>Overview</option><option>My projects</option><option>Subtitle editor</option><option>Voice studio</option><option>Test Khmer voice</option><option>Settings</option></select><div :class="['api-status', { offline: !apiOnline }]"><i></i>{{ apiOnline ? 'Local server connected' : 'Server offline' }}</div><button class="avatar-small">ST</button></div>
      </header>

      <div v-if="activeView === 'Overview'" class="page-wrap">
        <section class="welcome-row">
          <div><div class="eyebrow"><span class="sparkle">✳</span> YOUR TRANSLATION WORKSPACE</div><h1>Good morning, Studio <span>✳</span></h1><p class="welcome-subtitle">Bring your stories to life in Khmer.</p></div>
          <button class="primary-button" @click="openPicker"><span>＋</span> New project</button>
        </section>

        <section class="hero-banner">
          <div class="hero-glow"></div><div class="hero-art"><div class="poster poster-back"><span>山</span></div><div class="poster poster-front"><span>影</span></div><div class="play-orb">▶</div><div class="spark spark-a">✦</div><div class="spark spark-b">✧</div></div>
          <div class="hero-copy"><div class="hero-kicker"><span class="live-dot"></span> YOUR CREATIVE STUDIO</div><h2>From Chinese cinema<br>to <em>Khmer stories.</em></h2><p>Translate dialogue, shape subtitles, and make every story feel at home.</p><button class="hero-button" @click="openPicker">Start a translation <span>↗</span></button></div>
          <div class="hero-foot"><span>01 <i></i> 03</span><span>MADE FOR STORIES THAT TRAVEL</span></div>
        </section>

        <section class="stats-grid">
          <article class="stat-card"><div class="stat-top"><span>YOUR PROJECTS</span><span class="stat-icon lilac">▣</span></div><div class="stat-number">{{ jobs.length.toString().padStart(2, '0') }}<span class="stat-detail"> movies</span></div><div class="stat-note"><span class="stat-dot purple"></span> In your workspace</div></article>
          <article class="stat-card"><div class="stat-top"><span>READY TO REVIEW</span><span class="stat-icon peach">◷</span></div><div class="stat-number">{{ completedJobs.toString().padStart(2, '0') }}<span class="stat-detail"> projects</span></div><div class="stat-note"><span class="stat-dot orange"></span> Translation complete</div></article>
          <article class="stat-card language-card"><div class="stat-top"><span>LANGUAGE PAIR</span><span class="stat-icon mint">文</span></div><div class="language-pair"><span class="flag china">中</span><span class="pair-line">⟶</span><span class="flag khmer">ខ</span><strong>Chinese <small>to</small> Khmer</strong></div><div class="stat-note"><span class="stat-dot green"></span> Your default workflow</div></article>
        </section>

        <section class="projects-section">
          <div class="section-heading"><div><div class="section-kicker">IN THE WORKS</div><h2>Recent projects</h2></div><button class="text-button" @click="activeView = 'My projects'">View all projects <span>↗</span></button></div>

          <div v-if="jobs.length" class="project-list">
            <article v-for="job in jobs" :key="job.id" class="project-row"><div class="movie-thumb"><span>▶</span><i>FILM</i></div><div class="project-info"><strong>{{ job.filename }}</strong><div><span class="status-pill" :class="job.status">{{ job.status === 'uploaded' ? 'Ready to translate' : job.status === 'processing' ? `${job.progress}% · ${job.stage}` : job.status }}</span><span class="project-date">{{ formatDate(job.created_at) }}</span></div><small v-if="job.status === 'failed' && job.error_message" class="job-error">{{ job.error_message }}</small></div><div class="project-language"><span class="tiny-flag">中</span>Chinese <b>→</b> <span class="tiny-khmer">ខ</span>Khmer</div><div class="project-size">{{ formatSize(job.size_bytes) }}</div><button v-if="job.status === 'uploaded' || job.status === 'failed'" class="open-editor translate-action" @click="startTranslation(job)">{{ job.status === 'failed' ? 'Retry translation' : '✦ Translate movie' }}</button><button v-else-if="job.status === 'completed'" class="open-editor" @click="openEditor(job)">Preview & edit</button><span v-else class="processing-label">{{ job.progress }}%</span><button class="row-menu" aria-label="Remove project" @click="removeJob(job)">···</button></article>
          </div>
          <div v-else class="empty-projects"><div class="empty-icon">✳</div><div><strong>Your next story starts here</strong><p>Upload a Chinese movie to create your first Khmer subtitle project.</p></div><button class="outline-button" @click="openPicker">Upload a movie <span>↗</span></button></div>
        </section>

        <section class="workflow-row"><div class="workflow-intro"><div class="section-kicker">A SIMPLE WORKFLOW</div><h2>Every story, understood.</h2><p>From the first line to the final frame.</p></div><div class="workflow-steps"><div class="workflow-step"><span class="step-number">01</span><div class="step-icon upload-icon">↑</div><strong>Upload</strong><small>Bring in your movie</small></div><span class="step-arrow">→</span><div class="workflow-step"><span class="step-number">02</span><div class="step-icon translate-icon">文</div><strong>Translate</strong><small>Shape natural Khmer</small></div><span class="step-arrow">→</span><div class="workflow-step"><span class="step-number">03</span><div class="step-icon export-icon">↗</div><strong>Export</strong><small>Share your story</small></div></div></section>
        <footer class="footer"><span>© 2026 Sabay Studio</span><span>Made for stories that travel <b>✳</b></span><span>Chinese <i>→</i> Khmer</span></footer>
      </div>

      <div v-else class="page-wrap subpage-wrap">
        <section class="welcome-row subpage-heading">
          <div><div class="eyebrow"><span class="sparkle">✳</span> YOUR WORKSPACE</div><h1>{{ activeView }}</h1><p class="welcome-subtitle">{{ pageDescription }}</p></div>
          <button v-if="activeView === 'My projects'" class="primary-button" @click="openPicker"><span>＋</span> New project</button>
        </section>

        <section v-if="activeView === 'My projects'" class="subpage-card">
          <div class="section-heading"><div><div class="section-kicker">YOUR LIBRARY</div><h2>All projects <span class="result-count">{{ jobs.length }}</span></h2></div></div>
          <div v-if="jobs.length" class="project-list">
            <article v-for="job in jobs" :key="job.id" class="project-row"><div class="movie-thumb"><span>▶</span><i>FILM</i></div><div class="project-info"><strong>{{ job.filename }}</strong><div><span class="status-pill" :class="job.status">{{ job.status === 'uploaded' ? 'Ready to translate' : job.status === 'processing' ? `${job.progress}% · ${job.stage}` : job.status }}</span><span class="project-date">{{ formatDate(job.created_at) }}</span></div><small v-if="job.status === 'failed' && job.error_message" class="job-error">{{ job.error_message }}</small></div><div class="project-language"><span class="tiny-flag">中</span>Chinese <b>→</b> <span class="tiny-khmer">ខ</span>Khmer</div><div class="project-size">{{ formatSize(job.size_bytes) }}</div><button v-if="job.status === 'uploaded' || job.status === 'failed'" class="open-editor translate-action" @click="startTranslation(job)">{{ job.status === 'failed' ? 'Retry translation' : '✦ Translate movie' }}</button><button v-else-if="job.status === 'completed'" class="open-editor" @click="openEditor(job)">Preview & edit</button><span v-else class="processing-label">{{ job.progress }}%</span><button class="row-menu" aria-label="Remove project" @click="removeJob(job)">···</button></article>
          </div>
          <div v-else class="empty-projects"><div class="empty-icon">✳</div><div><strong>No projects yet</strong><p>Upload a Chinese movie to start your first Khmer subtitle project.</p></div><button class="outline-button" @click="openPicker">Upload a movie <span>↗</span></button></div>
        </section>

        <section v-else-if="activeView === 'Subtitle editor'" class="editor-layout">
          <div v-if="selectedJob" class="editor-toolbar"><div><div class="section-kicker">VIDEO PREVIEW & SUBTITLES</div><h2>{{ selectedJob.filename }}</h2></div><div class="editor-actions"><button class="outline-button" @click="exportSrt">Export SRT</button><button class="primary-button" :disabled="savingSubtitles" @click="saveSubtitles">{{ savingSubtitles ? 'Saving…' : 'Save edits' }}</button></div></div>
          <div v-if="selectedJob" class="editor-grid">
            <section class="video-card"><div class="video-stage"><video ref="videoPlayer" :key="selectedJob.id" :src="previewUrl" controls preload="metadata" @timeupdate="playerTime = $event.target.currentTime"><track kind="captions" /></video><div v-if="currentSubtitle" class="video-subtitle">{{ currentSubtitle.khmer }}</div></div><div class="video-meta"><span><i></i> Original movie</span><span>Preview subtitle overlay</span></div></section>
            <section class="subtitle-card"><div class="subtitle-heading"><div><strong>Subtitle lines</strong><small>{{ editorSegments.length }} cues · Khmer Unicode supported</small></div><button class="add-segment" @click="addSegment">＋ Add line</button></div><div v-if="!editorSegments.length" class="editor-empty"><span>▤</span><strong>No subtitle lines yet</strong><p>Add a line, then enter its Chinese dialogue, Khmer translation, and timing.</p></div><div v-for="(segment, index) in editorSegments" :key="segment.id" class="subtitle-segment"><div class="segment-top"><strong>LINE {{ String(index + 1).padStart(2, '0') }}</strong><button class="delete-segment" aria-label="Delete subtitle line" @click="editorSegments.splice(index, 1)">×</button></div><div class="time-inputs"><label>START (SEC)<input v-model.number="segment.start" type="number" min="0" step="0.1" @change="editorSegments.sort((a, b) => Number(a.start) - Number(b.start))" /></label><label>END (SEC)<input v-model.number="segment.end" type="number" min="0.1" step="0.1" /></label><button class="seek-button" title="Seek to subtitle start" @click="videoPlayer.currentTime = Number(segment.start)">↗</button></div><label class="dialogue-input">CHINESE ORIGINAL<textarea v-model="segment.chinese" rows="2" placeholder="输入中文对白…"></textarea></label><label class="dialogue-input khmer-input">KHMER TRANSLATION<textarea v-model="segment.khmer" rows="2" placeholder="បញ្ចូលអត្ថបទខ្មែរ…"></textarea></label></div></section>
          </div>
          <section v-else class="subpage-card feature-panel editor-project-picker"><div class="feature-symbol captions-symbol">▤</div><div class="section-kicker">SUBTITLE WORKSPACE</div><h2>Select a movie to preview and edit</h2><p>Choose an uploaded movie below. You can watch it, add timed subtitle lines, and export an SRT file.</p><div v-if="jobs.length" class="project-list feature-projects"><article v-for="job in jobs" :key="job.id" class="project-row"><div class="movie-thumb"><span>▶</span><i>FILM</i></div><div class="project-info"><strong>{{ job.filename }}</strong><div><span class="status-pill">{{ job.status === 'uploaded' ? 'Ready to edit' : job.status }}</span></div></div><button class="open-editor" @click="openEditor(job)">Open editor</button></article></div><button v-else class="outline-button" @click="openPicker">Upload a movie <span>↗</span></button></section>
        </section>

        <section v-else-if="activeView === 'Voice studio'" class="subpage-card feature-panel voice-studio">
          <div class="feature-symbol voice-symbol">&#9835;</div><div class="section-kicker">KHMER VOICE STUDIO</div><h2>Hear your movie in Khmer</h2><p>Choose a voice, then create a dubbed movie with the same voice previewed in Test Khmer voice.</p><div class="feature-tags"><span>Khmer speech</span><span>Timed dialogue</span><span>Dubbed MP4</span></div>
          <div class="voice-studio-choice"><strong>Voice for your movie</strong><div class="voice-choice-group">
            <button type="button" :class="['voice-choice', { selected: testVoiceChoice === 'girl' }]" :aria-pressed="testVoiceChoice === 'girl'" @click="testVoiceChoice = 'girl'"><span class="voice-choice-avatar girl-avatar">♀</span><span><strong>Girl voice</strong><small>Bopha · natural pitch</small></span></button>
            <button type="button" :class="['voice-choice', { selected: testVoiceChoice === 'boy' }]" :aria-pressed="testVoiceChoice === 'boy'" @click="testVoiceChoice = 'boy'"><span class="voice-choice-avatar boy-avatar">♂</span><span><strong>Boy voice</strong><small>Bopha · lower pitch</small></span></button>
          </div></div>
          <div v-if="jobs.some((job) => job.status === 'completed')" class="voice-projects">
            <article v-for="job in jobs.filter((item) => item.status === 'completed')" :key="job.id" class="voice-project">
              <div class="voice-project-heading"><div class="project-info"><strong>{{ job.filename }}</strong><small>Chinese &rarr; Khmer &middot; local voice</small></div>
                <button v-if="!job.dub_status || job.dub_status === 'failed' || job.dub_status === 'stale' || (job.dub_status === 'completed' && (job.dub_voice || 'girl') !== testVoiceChoice)" class="primary-button" @click="startDubbing(job)">{{ job.dub_status === 'failed' ? 'Retry Khmer voice' : job.dub_status === 'stale' ? 'Update dubbed movie' : job.dub_status === 'completed' ? `Regenerate with ${testVoiceChoice} voice` : 'Speak Khmer' }}</button>
                <span v-else-if="job.dub_status === 'processing'" class="processing-label">{{ job.dub_progress || 1 }}% &middot; Creating voice</span>
                <button v-else class="primary-button" @click="downloadDubbed(job)">Download dubbed movie</button>
              </div>
              <small v-if="job.dub_error" class="job-error">{{ job.dub_error }}</small>
              <video v-if="job.dub_status === 'completed'" class="dubbed-preview" :src="dubbedVideoUrl(job)" controls preload="metadata"></video>
            </article>
          </div>
          <div v-else class="editor-empty"><strong>Translate a movie first</strong><p>When Khmer dialogue is ready, come back here to make it speak.</p><button class="outline-button" @click="activeView = 'My projects'">Open my projects</button></div>
          <small class="voice-license">Voice: Bopha, a single female Khmer voice. Generated speech is licensed CC BY-SA 4.0 and needs attribution. <a href="https://pypi.org/project/kh-tts/" target="_blank" rel="noreferrer">Voice model license</a>.</small>
        </section>

        <section v-else-if="activeView === 'Test Khmer voice'" class="subpage-card feature-panel voice-test-panel">
          <div class="feature-symbol voice-symbol">&#9835;</div><div class="section-kicker">VOICE CHECK</div><h2>Test Khmer speech</h2><p>Enter a Khmer phrase and listen to the same voice used for movie dubbing.</p>
          <form class="voice-test-form" @submit.prevent="speakTestVoice">
            <fieldset class="voice-choice-group"><legend>CHOOSE A VOICE</legend>
              <button type="button" :class="['voice-choice', { selected: testVoiceChoice === 'girl' }]" :aria-pressed="testVoiceChoice === 'girl'" @click="testVoiceChoice = 'girl'"><span class="voice-choice-avatar girl-avatar">♀</span><span><strong>Girl voice</strong><small>Bopha · natural pitch</small></span></button>
              <button type="button" :class="['voice-choice', { selected: testVoiceChoice === 'boy' }]" :aria-pressed="testVoiceChoice === 'boy'" @click="testVoiceChoice = 'boy'"><span class="voice-choice-avatar boy-avatar">♂</span><span><strong>Boy voice</strong><small>Bopha · lower pitch</small></span></button>
            </fieldset>
            <label for="khmer-voice-test-text">KHMER TEXT</label>
            <textarea id="khmer-voice-test-text" v-model="testVoiceText" maxlength="1200" rows="5" placeholder="Type Khmer text here…"></textarea>
            <div class="voice-test-actions"><small>{{ testVoiceText.length }} / 1200</small><button class="primary-button" type="submit" :disabled="isSpeakingTestVoice">{{ isSpeakingTestVoice ? 'Generating voice…' : 'Speak Khmer' }}</button></div>
          </form>
          <p v-if="testVoiceError" class="voice-test-error" role="alert">{{ testVoiceError }}</p>
          <audio v-if="testVoiceAudioUrl" id="khmer-voice-test-audio" class="voice-test-audio" :src="testVoiceAudioUrl" controls autoplay></audio>
          <small class="voice-license">Voice: Bopha, a single female Khmer voice. Generated speech is licensed CC BY-SA 4.0 and needs attribution.</small>
        </section>

        <section v-else class="subpage-card settings-panel">
          <div class="section-kicker">WORKSPACE SETUP</div><h2>Settings</h2><p>Local development configuration for Sabay Studio.</p>
          <div class="setting-row"><div><strong>API connection</strong><small>FastAPI service status</small></div><span :class="['setting-status', { offline: !apiOnline }]"><i></i>{{ apiOnline ? 'Connected' : 'Offline' }}</span></div>
          <div class="setting-row"><div><strong>Language pair</strong><small>Default translation direction</small></div><span class="setting-value">Chinese <b>→</b> Khmer</span></div>
          <div class="setting-row"><div><strong>AI provider</strong><small>Configured in backend/.env</small></div><span class="setting-value">{{ aiProvider === 'local' ? 'Local models · no API charge' : 'OpenAI · usage billed' }}</span></div>
          <div class="setting-row"><div><strong>Temporary storage</strong><small>Uploaded movies are stored on this device’s server</small></div><span class="setting-value">24 hour retention</span></div>
        </section>
        <footer class="footer"><span>© 2026 Sabay Studio</span><span>Made for stories that travel <b>✳</b></span><span>Chinese <i>→</i> Khmer</span></footer>
      </div>
    </main>

    <input ref="filesInput" class="file-input" type="file" accept=".mp4,.mkv,.mov,video/mp4,video/x-matroska,video/quicktime" multiple @change="uploadFiles($event.target.files); $event.target.value = ''" />
    <div v-if="isDragging" class="drop-overlay" @dragover.prevent @dragleave.prevent="isDragging = false" @drop.prevent="isDragging = false; uploadFiles($event.dataTransfer.files)"><div><span>↑</span><h2>Drop your movie here</h2><p>MP4, MKV, or MOV · up to 2 GB</p></div></div>
    <div v-if="isUploading" class="upload-toast"><span class="spinner"></span><div><strong>Uploading movie…</strong><div class="progress-track"><i :style="{ width: `${uploadProgress}%` }"></i></div></div><b>{{ uploadProgress }}%</b></div>
    <div v-if="notice" class="notice-toast" role="status"><span>✳</span>{{ notice }}<button @click="notice = ''">×</button></div>
  </div>
</template>

<style scoped>
.file-input{display:none}.drop-overlay{position:fixed;inset:0;z-index:10;background:#171523e8;backdrop-filter:blur(8px);display:grid;place-items:center;padding:20px}.drop-overlay>div{width:min(560px,100%);height:320px;border:1px dashed #b4a0fa;border-radius:24px;background:#242130;display:grid;align-content:center;justify-items:center;color:white}.drop-overlay>div>span{font-size:32px;color:#c2adff}.drop-overlay h2{margin:18px 0 6px;font-size:26px}.drop-overlay p{color:#aaa6b5}.upload-toast,.notice-toast{position:fixed;z-index:12;bottom:24px;right:24px;display:flex;align-items:center;gap:14px;background:#fff;border:1px solid #eceaf1;box-shadow:0 12px 36px #261d3722;border-radius:14px;padding:15px 18px;color:#252337;max-width:min(480px,calc(100vw - 32px));font-size:13px}.upload-toast{min-width:300px}.upload-toast>div{flex:1}.upload-toast strong{font-size:13px}.upload-toast>b{font-size:12px;color:#777}.progress-track{height:4px;border-radius:4px;background:#eeeaf7;margin-top:9px;overflow:hidden}.progress-track i{height:100%;background:#8872e6;display:block;transition:width .2s}.spinner{width:18px;height:18px;border:2px solid #e7e1fb;border-top-color:#806be0;border-radius:50%;animation:spin .8s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}.notice-toast{line-height:1.5}.notice-toast>span{color:#826bd7}.notice-toast button{border:0;background:none;color:#888;font-size:20px;margin-left:4px;cursor:pointer}
.voice-studio{align-items:stretch}.voice-studio>.feature-symbol,.voice-studio>.section-kicker,.voice-studio>h2,.voice-studio>p,.voice-studio>.feature-tags{align-self:center}.voice-projects{width:min(820px,100%);margin:30px auto 0;display:grid;gap:14px;text-align:left}.voice-project{padding:20px;border:1px solid #eceaf1;border-radius:16px;background:#fff}.voice-project-heading{display:flex;align-items:center;justify-content:space-between;gap:16px}.voice-project-heading .project-info{min-width:0}.voice-project-heading .project-info strong{display:block;overflow-wrap:anywhere}.voice-project-heading .project-info small{display:block;margin-top:6px;color:#85818f}.dubbed-preview{display:block;width:100%;max-height:480px;margin-top:18px;background:#171523;border-radius:12px}.voice-license{display:block;max-width:820px;margin:20px auto 0;color:#888493;font-size:11px;line-height:1.6;text-align:left}.voice-license a{color:#7663c7}@media(max-width:620px){.voice-project-heading{align-items:flex-start;flex-direction:column}.voice-project-heading .primary-button{width:100%}}
.voice-test-panel>.feature-symbol,.voice-test-panel>.section-kicker,.voice-test-panel>h2,.voice-test-panel>p{align-self:center}.voice-test-form{width:min(640px,100%);margin:28px auto 0;text-align:left}.voice-test-form>label{display:block;margin-bottom:9px;color:#777381;font-size:10px;font-weight:750;letter-spacing:.12em}.voice-test-form textarea{display:block;width:100%;min-height:140px;resize:vertical;padding:16px;border:1px solid #e7e4ed;border-radius:12px;background:#fff;color:#292638;font:inherit;font-size:18px;line-height:1.7;outline:none}.voice-test-form textarea:focus{border-color:#8974df;box-shadow:0 0 0 3px #8974df20}.voice-test-actions{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-top:14px}.voice-test-actions small{color:#8c8996}.voice-test-actions .primary-button{min-width:160px}.voice-test-error{color:#b64242!important}.voice-test-audio{display:block;width:min(640px,100%);margin:20px auto 0}.voice-test-panel .voice-license{margin-top:24px}
.voice-choice-group{display:flex;gap:12px;margin:0 0 22px;padding:0;border:0}.voice-choice-group legend{margin-bottom:9px;color:#777381;font-size:10px;font-weight:750;letter-spacing:.12em}.voice-choice{display:flex;align-items:center;gap:11px;flex:1;padding:12px;border:1px solid #e7e4ed;border-radius:12px;background:#fff;text-align:left;color:#302c40;cursor:pointer}.voice-choice.selected{border-color:#8974df;background:#f8f6ff;box-shadow:0 0 0 2px #8974df18}.voice-choice-avatar{display:grid;place-items:center;width:38px;height:38px;border-radius:11px;font-size:20px}.girl-avatar{color:#8a61d4;background:#eee8fb}.boy-avatar{color:#517bb6;background:#e9f0fa}.voice-choice strong,.voice-choice small{display:block}.voice-choice strong{font-size:13px}.voice-choice small{margin-top:4px;color:#8c8996;font-size:11px}
.voice-studio-choice{width:min(640px,100%);margin:24px auto 0;text-align:left}.voice-studio-choice>strong{display:block;margin-bottom:10px;color:#777381;font-size:11px;letter-spacing:.04em}.voice-studio-choice .voice-choice-group{margin-bottom:0}
</style>
