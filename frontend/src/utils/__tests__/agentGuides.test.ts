/**
 * The agent guides the MCP server serves (api/graphlagoon/mcp/guides/) are
 * generated from the same text as the "Ask an AI" prompts. This test fails
 * when the committed files are stale: run `npm run agent-guides`.
 */
import { existsSync, mkdirSync, readFileSync, readdirSync, unlinkSync, writeFileSync } from 'fs'
import { join, resolve } from 'path'
import { describe, expect, it } from 'vitest'
import { buildAgentGuides } from '../agentGuides'
import { CURATED_ICON_NAMES } from '../IconAtlas'
import { stylePresetReference } from '../stylePresetSkill'

const DIR = resolve(__dirname, '../../../../api/graphlagoon/mcp/guides')
const UPDATE = process.env.UPDATE_AGENT_GUIDES === '1'

function expectedFiles(): Record<string, string> {
  const guides = buildAgentGuides()
  const files: Record<string, string> = {}
  for (const g of guides) files[`${g.topic}.md`] = g.markdown
  files['index.json'] =
    JSON.stringify(guides.map(({ topic, title, summary }) => ({ topic, title, summary })), null, 2) + '\n'
  return files
}

describe('agent guides', () => {
  it('match the files the MCP server serves (npm run agent-guides)', () => {
    const files = expectedFiles()
    if (UPDATE) {
      mkdirSync(DIR, { recursive: true })
      for (const name of readdirSync(DIR)) {
        if ((name.endsWith('.md') || name.endsWith('.json')) && !(name in files)) unlinkSync(join(DIR, name))
      }
      for (const [name, text] of Object.entries(files)) writeFileSync(join(DIR, name), text)
    }
    const stale = Object.entries(files).filter(
      ([name, text]) => !existsSync(join(DIR, name)) || readFileSync(join(DIR, name), 'utf8') !== text,
    )
    const extra = existsSync(DIR)
      ? readdirSync(DIR).filter((n) => (n.endsWith('.md') || n.endsWith('.json')) && !(n in files))
      : []
    expect({ stale: stale.map(([n]) => n), extra }, 'stale agent guides: run `npm run agent-guides`').toEqual({
      stale: [],
      extra: [],
    })
  })

  it('name only icons the canvas can draw', () => {
    const text = stylePresetReference(['force'], null)
    const shape = text.slice(text.indexOf('```json'), text.indexOf('Field rules'))
    const named = [...shape.matchAll(/"(?:[A-Za-z]+|fallbackIcon)": "([a-z][a-z0-9-]*)"/g)]
      .map((m) => m[1])
      .filter((v) => !['force', 'linear', 'right', 'node', 'context', 'tooltip', 'status'].includes(v))
    const fromIconMaps = [...shape.matchAll(/(?:Icons|valueIcons)": \{([^}]*)\}/g)].flatMap((m) =>
      [...m[1].matchAll(/: "([^"]+)"/g)].map((x) => x[1]),
    )
    expect(fromIconMaps.length).toBeGreaterThan(0)
    for (const icon of [...fromIconMaps, ...named.filter((n) => fromIconMaps.includes(n))]) {
      expect(CURATED_ICON_NAMES).toContain(icon)
    }
  })

  it('tell the agent where each answer goes and never ask it to interview anyone', () => {
    for (const g of buildAgentGuides()) {
      expect(g.markdown.startsWith(`# ${g.title}\n`)).toBe(true)
      expect(g.markdown).not.toMatch(/ask me|How to help me|paste it into/i)
      expect(g.summary.length).toBeGreaterThan(10)
    }
    const topics = buildAgentGuides().map((g) => g.topic)
    expect(new Set(topics).size).toBe(topics.length)
  })
})
