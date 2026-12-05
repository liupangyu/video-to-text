/**
 * video-to-text — DSH 插件（只有宿主半，没有界面）。
 *
 *  - tools：video_check_env / video_transcribe / video_read_transcript / video_notes / video_verify_notes
 *  - systemPrompt：一小段规则（只转公开或有权使用的视频、笔记只依据逐字稿、带时间点）
 *  - commands：/v2t 查看环境是否就绪
 *
 * 所有活都交给同目录 scripts/vtt.py（与 skill、MCP server、命令行是同一套脚本）。
 * 不 import 任何宿主内部包，靠 Cordis 服务名注入；哪个服务没有就跳过，不会拖垮启动。
 */
import os from 'node:os'
import path from 'node:path'
import { existsSync, readFileSync } from 'node:fs'

import { runVtt, resolvePython, transcriptText, clip, ROOT } from './runner.js'

export const VERSION = '1.0.0'
export const name = 'video-to-text'

const TEMPLATES = ['auto', 'general', 'lecture', 'interview', 'science', 'meeting']

export const DEFAULTS = Object.freeze({
  pythonPath: '',
  outDir: '',
  model: '',
  language: 'zh',
  timeoutMinutes: 180,
  sectionOrder: 3090,
  env: {},
})

export function resolveConfig(config) {
  const raw = config && typeof config === 'object' ? config : {}
  const str = (v, d) => (typeof v === 'string' ? v : d)
  return {
    pythonPath: str(raw.pythonPath, ''),
    outDir: str(raw.outDir, '') || path.join(os.homedir(), 'vtt-output'),
    model: str(raw.model, ''),
    language: str(raw.language, 'zh') || 'zh',
    timeoutMinutes: Number.isFinite(raw.timeoutMinutes) && raw.timeoutMinutes > 0 ? Number(raw.timeoutMinutes) : DEFAULTS.timeoutMinutes,
    sectionOrder: Number.isFinite(raw.sectionOrder) ? Number(raw.sectionOrder) : DEFAULTS.sectionOrder,
    env: raw.env && typeof raw.env === 'object' ? Object.fromEntries(Object.entries(raw.env).filter(([, v]) => typeof v === 'string')) : {},
  }
}

export function promptText() {
  return [
    '## 视频转文字（video-to-text 插件）',
    '用户给视频链接/分享文案/本地视频并想要文字稿、字幕或笔记时，用 video_* 工具：',
    '- 先 video_transcribe（本机转写，长视频要几分钟以上，先告诉用户在转）；出错先 video_check_env。',
    '- 写笔记：配置了接口就用 video_notes；否则用 video_read_transcript 读全文后自己按模板写，再用 video_verify_notes 校验时间点。',
    '- 只处理公开或用户有权使用的视频，不绕登录/会员/付费；笔记只依据逐字稿、每个要点带 [mm:ss]、拿不准标（待核），不编造。',
  ].join('\n')
}

const text = value => [{ type: 'text', text: value }]
const OUTPUT = {
  schema: {
    type: 'object',
    properties: { ok: { type: 'boolean' }, text: { type: 'string' } },
    required: ['ok', 'text'],
    additionalProperties: false,
  },
  render: (_args, value) => text(String(value?.text ?? '')),
}

function done(ok, body) {
  return { ok, text: clip(typeof body === 'string' ? body : JSON.stringify(body, null, 1)) }
}

function failText(r) {
  if (r.json?.error) return `[${r.json.error}] ${r.json.message}${r.json.hint ? `\n建议：${r.json.hint}` : ''}`
  const tail = String(r.stderr || r.stdout || '').trim().split(/\r?\n/).slice(-8).join('\n')
  return tail || `脚本退出码 ${r.code}`
}

export function createTools({ cfg, logger, run = runVtt }) {
  const python = resolvePython(cfg.pythonPath)
  const timeoutMs = cfg.timeoutMinutes * 60000
  const call = (args, extra = {}) => run(python, args, { timeoutMs, env: cfg.env, ...extra })

  const tool = (toolName, description, properties, required, execute, concurrent = true) => ({
    name: toolName,
    description,
    parameters: { type: 'object', properties, required, additionalProperties: false },
    isConcurrencySafe: () => concurrent,
    output: OUTPUT,
    async execute(args, exec) {
      try {
        return await execute(args ?? {}, exec)
      } catch (error) {
        logger?.warn?.(`video-to-text: ${toolName} 出错：${error?.message ?? error}`)
        return done(false, `出错：${error?.message ?? error}`)
      }
    },
  })

  return [
    tool('video_check_env',
      '检查本机转写环境：Python、ffmpeg、faster-whisper、yt-dlp、显卡、笔记接口是否就绪。第一次用或出错时先调用。',
      {}, [],
      async () => {
        const r = await call(['doctor', '--json'], { timeoutMs: 60000 })
        if (!r.json) return done(false, failText(r))
        const j = r.json
        const lines = [
          `Python：${j.python}　平台：${j.platform}　脚本版本：${j.version}`,
          `ffmpeg：${j.ffmpeg ?? '没找到'}`,
          `faster-whisper：${j.faster_whisper ?? '没装'}　yt-dlp：${j.yt_dlp ?? '没装'}　显卡(CUDA)：${j.cuda_devices}`,
          `默认模型：${j.model_size}　笔记接口：${j.notes_api ? '已配置' : '没配置（可让模型自己读逐字稿写笔记）'}`,
          j.ready_transcribe ? '可以转写本地文件。' : `还不能转写，缺：${j.missing.join('、')}。安装方法见插件目录 references/01-install.md`,
          j.ready_url ? '可以直接贴链接。' : '贴链接需要先装 yt-dlp（pip install -U yt-dlp）。',
        ]
        return done(Boolean(j.ready_transcribe), lines.join('\n'))
      }),

    tool('video_transcribe',
      '把视频链接（抖音/B站/YouTube 等公开视频，可直接粘分享文案）或本地音视频文件在本机转成带时间点的逐字稿，输出 txt/srt/md/json。只处理公开或用户有权使用的视频。',
      {
        input: { type: 'string', description: '视频链接、分享文案或本地文件绝对路径' },
        out_dir: { type: 'string', description: '输出目录，默认 用户主目录/vtt-output' },
        model: { type: 'string', description: 'tiny/base/small/medium/large-v3/large-v3-turbo，默认 small' },
        language: { type: 'string', description: 'zh/en/ja… 或 auto，默认 zh' },
        chunk_min: { type: 'number', description: '长音频每段分钟数，默认 20' },
        notes: { type: 'boolean', description: '转完是否用已配置的接口生成笔记' },
        template: { type: 'string', enum: TEMPLATES, description: '笔记模板，默认 auto' },
      },
      ['input'],
      async (args, exec) => {
        const input = String(args.input ?? '').trim()
        if (!input) return done(false, '缺少 input（视频链接或文件路径）')
        const argv = ['run', input, '-o', String(args.out_dir || cfg.outDir), '--json',
          '-l', String(args.language || cfg.language)]
        const model = args.model || cfg.model
        if (model) argv.push('-m', String(model))
        if (Number.isFinite(args.chunk_min)) argv.push('--chunk-min', String(args.chunk_min))
        if (args.notes) argv.push('--notes', '--template', TEMPLATES.includes(args.template) ? args.template : 'auto')
        const r = await call(argv, { signal: exec?.signal })
        if (!r.ok) return done(false, failText(r))
        const j = r.json
        let preview = ''
        if (j.files?.json && existsSync(j.files.json)) {
          const t = transcriptText(j.files.json)
          preview = t.text.length > 1500 ? `${t.text.slice(0, 1500)}……（未完，用 video_read_transcript 继续读）` : t.text
        }
        const files = Object.entries(j.files ?? {}).map(([k, v]) => `- ${k}：${v}`).join('\n')
        const verify = j.verify ? `\n笔记时间点校验：${j.verify.note}` : ''
        return done(true, `转写完成：${j.title}（${j.duration}，${j.segments} 句，待核 ${j.low_conf} 句，模型 ${j.model}）\n${files}${verify}\n\n开头预览：\n${preview}`)
      }, false),

    tool('video_read_transcript',
      '分页读取逐字稿（带时间点的段落），供你自己整理笔记。传 video_transcribe 返回的 .json 路径。',
      {
        path: { type: 'string', description: '逐字稿 .json 路径' },
        offset: { type: 'number', description: '从第几个字符开始，默认 0' },
        max_chars: { type: 'number', description: '本次最多返回多少字，默认 12000' },
      },
      ['path'],
      async (args) => {
        const p = String(args.path ?? '')
        if (!p.endsWith('.json') || !existsSync(p)) return done(false, `找不到逐字稿 json：${p}`)
        const t = transcriptText(p)
        const off = Math.max(0, Math.floor(Number(args.offset) || 0))
        const n = Math.max(500, Math.floor(Number(args.max_chars) || 12000))
        const chunk = t.text.slice(off, off + n)
        const next = off + chunk.length < t.text.length ? off + chunk.length : null
        return done(true, `《${t.title}》（${t.duration}，共 ${t.text.length} 字，本次 ${off}–${off + chunk.length}${next != null ? `，下一页 offset=${next}` : '，已读完'}）\n\n${chunk}`)
      }),

    tool('video_notes',
      '用环境变量或插件配置里的 VTT_API_BASE / VTT_LLM_MODEL / VTT_API_KEY（任意 OpenAI 兼容接口）把逐字稿整理成结构化笔记。没配置接口时改用 video_read_transcript 自己写。',
      {
        transcript: { type: 'string', description: '逐字稿 .json 路径' },
        template: { type: 'string', enum: TEMPLATES, description: '网课 lecture / 访谈 interview / 科普 science / 会议 meeting / 通用 general，默认 auto' },
      },
      ['transcript'],
      async (args, exec) => {
        const p = String(args.transcript ?? '')
        if (!existsSync(p)) return done(false, `找不到逐字稿：${p}`)
        const tpl = TEMPLATES.includes(args.template) ? args.template : 'auto'
        const r = await call(['notes', p, '--template', tpl, '--json'], { signal: exec?.signal })
        if (!r.ok) return done(false, failText(r))
        const notes = existsSync(r.json.notes) ? readFileSync(r.json.notes, 'utf8') : ''
        return done(true, `笔记已保存：${r.json.notes}\n时间点校验：${r.json.verify?.note ?? '未校验'}\n\n${notes}`)
      }, false),

    tool('video_verify_notes',
      '校验笔记文件里引用的 [mm:ss] 时间点是否都能在逐字稿里找到，防止编造。',
      {
        notes: { type: 'string', description: '笔记 .md 文件路径' },
        transcript: { type: 'string', description: '逐字稿 .json 路径' },
      },
      ['notes', 'transcript'],
      async (args) => {
        const r = await call(['verify', String(args.notes ?? ''), String(args.transcript ?? ''), '--json'], { timeoutMs: 60000 })
        if (!r.json) return done(false, failText(r))
        const j = r.json
        if (j.error) return done(false, failText(r))
        return done(Boolean(j.pass), `引用 ${j.citations} 处，对上 ${j.matched} 处。${j.note}${j.unmatched?.length ? `：${j.unmatched.join('、')}` : ''}`)
      }),
  ]
}

export function apply(ctx, config) {
  const cfg = resolveConfig(config)

  ctx.inject(['systemPrompt'], (promptCtx) => {
    try {
      const dispose = promptCtx.systemPrompt.section({
        name: 'video-to-text:rules',
        order: cfg.sectionOrder,
        text: () => promptText(),
      })
      return () => { try { dispose?.() } catch { /* ignore */ } }
    } catch (error) {
      ctx.logger?.warn?.(`video-to-text: 提示词区段没挂上：${error?.message ?? error}`)
      return () => {}
    }
  })

  ctx.inject(['tools'], (toolCtx) => {
    try {
      const definitions = createTools({ cfg, logger: toolCtx.logger ?? ctx.logger })
      const disposers = definitions.map(definition => toolCtx.tools.register(definition))
      return () => {
        for (const dispose of disposers) { try { dispose?.() } catch { /* ignore */ } }
      }
    } catch (error) {
      ctx.logger?.warn?.(`video-to-text: 工具没注册上：${error?.message ?? error}`)
      return () => {}
    }
  })

  ctx.inject(['commands'], (commandCtx) => {
    try {
      const dispose = commandCtx.commands.register({
        name: 'v2t',
        description: '视频转文字：检查本机环境是否就绪',
        handler: async () => {
          const [check] = createTools({ cfg, logger: ctx.logger })
          const r = await check.execute({})
          return { kind: r.ok ? 'success' : 'error', text: `video-to-text ${VERSION}（输出目录：${cfg.outDir}）\n${r.text}\n插件目录：${ROOT}` }
        },
      })
      return () => { try { dispose?.() } catch { /* ignore */ } }
    } catch (error) {
      ctx.logger?.warn?.(`video-to-text: /v2t 命令没注册上：${error?.message ?? error}`)
      return () => {}
    }
  })
}
