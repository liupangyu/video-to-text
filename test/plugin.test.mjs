import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, writeFileSync, readFileSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import os from 'node:os'
import path from 'node:path'
import { apply, resolveConfig, promptText } from '../lib/index.js'
import { lastJson, resolvePython, clip } from '../lib/runner.js'

// 用假转写器（VTT_MOCK_ASR=1）跑真实的 Python 脚本，不需要 whisper 模型、不联网
function mountPlugin(config) {
  const tools = {}; let section; let cmd
  const ctx = {
    logger: { warn: () => {} },
    inject(names, fn) {
      if (names[0] === 'tools') fn({ tools: { register: d => { tools[d.name] = d; return () => {} } } })
      if (names[0] === 'systemPrompt') fn({ systemPrompt: { section: s => { section = s; return () => {} } } })
      if (names[0] === 'commands') fn({ commands: { register: c => { cmd = c; return () => {} } } })
    },
  }
  apply(ctx, config)
  return { tools, section, cmd }
}

function makeTone(dir, seconds = 12) {
  const wav = path.join(dir, '测试 音频.wav')
  execFileSync('ffmpeg', ['-v', 'error', '-y', '-f', 'lavfi', '-i', `sine=frequency=440:duration=${seconds}`, '-ac', '1', '-ar', '16000', wav])
  return wav
}

test('helpers', () => {
  assert.deepEqual(lastJson('log\n{"a":1}\n'), { a: 1 })
  assert.equal(lastJson('no json'), null)
  assert.equal(resolvePython('', {}, 'win32'), 'python')
  assert.equal(resolvePython('', {}, 'linux'), 'python3')
  assert.equal(resolvePython('', { VTT_PYTHON: '/x/python' }, 'linux'), '/x/python')
  assert.equal(resolvePython('/y/py', { VTT_PYTHON: '/x/python' }, 'linux'), '/y/py')
  assert.match(clip('a'.repeat(30), 10), /省略/)
  const c = resolveConfig({ timeoutMinutes: -1, env: { A: 'b', B: 3 } })
  assert.equal(c.timeoutMinutes, 180)
  assert.deepEqual(c.env, { A: 'b' })
  assert.match(promptText(), /不绕登录/)
})

test('registers 5 tools, prompt section and /v2t', () => {
  const { tools, section, cmd } = mountPlugin({})
  assert.deepEqual(Object.keys(tools).sort(), ['video_check_env', 'video_notes', 'video_read_transcript', 'video_transcribe', 'video_verify_notes'])
  for (const t of Object.values(tools)) {
    assert.equal(t.parameters.type, 'object')
    assert.equal(typeof t.execute, 'function')
  }
  assert.equal(tools.video_transcribe.isConcurrencySafe(), false)
  assert.ok(section.text().length < 600, '每轮注入的提示词要短')
  assert.equal(cmd.name, 'v2t')
})

test('end to end with mock ASR + mock notes API', async () => {
  const dir = mkdtempSync(path.join(os.tmpdir(), 'v2t-'))
  const wav = makeTone(dir)
  const out = path.join(dir, 'out')
  // 本机假的 OpenAI 兼容接口
  const http = await import('node:http')
  const server = http.createServer((req, res) => {
    let body = ''
    req.on('data', d => { body += d })
    req.on('end', () => {
      const user = JSON.parse(body).messages.at(-1).content
      const first = (user.match(/\[(\d{2}:\d{2})\]/) || [])[1] || '00:00'
      res.setHeader('Content-Type', 'application/json')
      res.end(JSON.stringify({ choices: [{ message: { content: `## 一句话总结\n测试 [${first}]` } }] }))
    })
  })
  await new Promise(r => server.listen(0, '127.0.0.1', r))
  const port = server.address().port
  try {
    const { tools, cmd } = mountPlugin({
      outDir: out,
      env: { VTT_MOCK_ASR: '1', VTT_API_BASE: `http://127.0.0.1:${port}/v1`, VTT_LLM_MODEL: 'mock', VTT_API_KEY: 'x' },
    })
    let r = await tools.video_check_env.execute({})
    assert.match(r.text, /ffmpeg/)

    r = await tools.video_transcribe.execute({ input: wav, chunk_min: 0 })
    assert.ok(r.ok, r.text)
    assert.match(r.text, /转写完成/)
    assert.match(r.text, /\[00:00\]/)
    const jsonPath = r.text.match(/- json：(.+)/)[1].trim()

    r = await tools.video_read_transcript.execute({ path: jsonPath, max_chars: 500 })
    assert.ok(r.ok); assert.match(r.text, /已读完/)

    r = await tools.video_notes.execute({ transcript: jsonPath, template: 'general' })
    assert.ok(r.ok, r.text); assert.match(r.text, /笔记已保存/); assert.match(r.text, /全部能在逐字稿里找到/)
    const notesPath = r.text.match(/笔记已保存：(.+)/)[1].trim()

    r = await tools.video_verify_notes.execute({ notes: notesPath, transcript: jsonPath })
    assert.ok(r.ok, r.text)
    writeFileSync(notesPath, readFileSync(notesPath, 'utf8') + '\n- 编造 [59:59]')
    r = await tools.video_verify_notes.execute({ notes: notesPath, transcript: jsonPath })
    assert.equal(r.ok, false); assert.match(r.text, /59:59/)

    r = await tools.video_transcribe.execute({ input: path.join(dir, 'nope.mp4') })
    assert.equal(r.ok, false); assert.match(r.text, /E17/)

    r = await tools.video_transcribe.execute({ input: '' })
    assert.equal(r.ok, false)

    const c = await cmd.handler({})
    assert.match(c.text, /video-to-text 1\.0\.0/)
  } finally {
    server.close()
  }
})

test('missing python is reported, not thrown', async () => {
  const { tools } = mountPlugin({ pythonPath: '/no/such/python-xyz' })
  const r = await tools.video_check_env.execute({})
  assert.equal(r.ok, false)
  assert.match(r.text, /找不到 Python/)
})
