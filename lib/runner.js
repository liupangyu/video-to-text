/**
 * 调本机 Python 跑 scripts/vtt.py：只用参数数组（不经 shell），stdout 最后一行是 JSON。
 * 插件自己不下载、不转写，全部交给同一套 Python 脚本，保证和 skill / MCP / 命令行行为一致。
 */
import { execFile } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
export const VTT = path.join(ROOT, 'scripts', 'vtt.py')
export const MAX_OUTPUT = 20000

export function clip(text, max = MAX_OUTPUT) {
  const value = String(text ?? '')
  if (value.length <= max) return value
  return `${value.slice(0, max)}\n…（输出太长，后面 ${value.length - max} 个字符省略）`
}

/** 选 Python：配置 > 环境变量 VTT_PYTHON > 系统默认（Windows 用 python，其他用 python3）。 */
export function resolvePython(configured, env = process.env, platform = process.platform) {
  const pick = [configured, env.VTT_PYTHON].find(v => typeof v === 'string' && v.trim() !== '')
  if (pick) return pick.trim()
  return platform === 'win32' ? 'python' : 'python3'
}

/** 取 stdout 里最后一行能解析的 JSON。 */
export function lastJson(stdout) {
  const lines = String(stdout ?? '').trim().split(/\r?\n/).reverse()
  for (const line of lines) {
    const s = line.trim()
    if (!s.startsWith('{')) continue
    try { return JSON.parse(s) } catch { /* 继续往上找 */ }
  }
  return null
}

/**
 * @param {string} python
 * @param {string[]} args vtt.py 后面的参数
 * @param {{timeoutMs?: number, env?: object, signal?: AbortSignal}} opts
 */
export function runVtt(python, args, opts = {}) {
  return new Promise((resolve) => {
    if (!existsSync(VTT)) {
      resolve({ ok: false, code: -1, json: null, stdout: '', stderr: `找不到脚本 ${VTT}，插件包不完整` })
      return
    }
    const env = { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1', ...(opts.env ?? {}) }
    execFile(python, [VTT, ...args], {
      cwd: ROOT,
      env,
      windowsHide: true,
      maxBuffer: 64 * 1024 * 1024,
      timeout: opts.timeoutMs ?? 0,
      signal: opts.signal,
      encoding: 'utf8',
    }, (error, stdout, stderr) => {
      const json = lastJson(stdout)
      if (error && error.code === 'ENOENT') {
        resolve({ ok: false, code: -1, json, stdout, stderr: `找不到 Python（${python}）。请先安装 Python 3.9+，或在插件配置 pythonPath / 环境变量 VTT_PYTHON 里填 python 的完整路径。` })
        return
      }
      if (error && error.killed) {
        resolve({ ok: false, code: -2, json, stdout, stderr: `超时被停止（${Math.round((opts.timeoutMs ?? 0) / 60000)} 分钟）。已转完的分段有缓存，再调用一次会接着转。` })
        return
      }
      const code = error ? (typeof error.code === 'number' ? error.code : 1) : 0
      resolve({ ok: code === 0 && json != null && !json.error, code, json, stdout, stderr })
    })
  })
}

function ts(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0))
  const h = Math.floor(s / 3600); const m = Math.floor((s % 3600) / 60); const r = s % 60
  const p = n => String(n).padStart(2, '0')
  return h ? `${p(h)}:${p(m)}:${p(r)}` : `${p(m)}:${p(r)}`
}

/** 读 transcribe 生成的 .json，按段落拼成带时间点的文本（停顿 2.5 秒或超过 220 字换段，与 Python 端一致）。 */
export function transcriptText(jsonPath) {
  const data = JSON.parse(readFileSync(jsonPath, 'utf8'))
  const out = []; let buf = []; let start = null; let lastEnd = null; let n = 0
  for (const seg of data.segments ?? []) {
    if (buf.length && ((seg.start - (lastEnd ?? seg.start)) > 2.5 || n > 220)) {
      out.push(`[${ts(start)}] ${buf.join('')}`); buf = []; start = null; n = 0
    }
    if (start == null) start = seg.start
    const t = seg.text + (seg.low_conf ? '〔待核〕' : '')
    buf.push(t); n += t.length; lastEnd = seg.end
  }
  if (buf.length) out.push(`[${ts(start)}] ${buf.join('')}`)
  return { title: data.title ?? '', duration: ts(data.duration), text: out.join('\n') }
}
