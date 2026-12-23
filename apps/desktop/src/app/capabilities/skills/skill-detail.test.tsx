// @vitest-environment jsdom
import { QueryClientProvider, useQuery } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type * as HermesApi from '@/hermes'
import { queryClient } from '@/lib/query-client'
import type { SkillInfo } from '@/types/hermes'

import { SkillDetail } from './skill-detail'
import { SkillFiles } from './skill-files'
import { skillsQueryKey } from './skills-data'

const setSkillLocked = vi.fn()
const notifyError = vi.fn()

vi.mock('@/hermes', async importOriginal => ({
  ...(await importOriginal<typeof HermesApi>()),
  getSkillContent: async (name: string) => ({ content: `---\nname: ${name}\n---\n\n# body\n`, name, path: '', files: ['SKILL.md', 'references/notes.md'] }),
  setSkillLocked: (name: string, locked: boolean, profile?: unknown) => setSkillLocked(name, locked, profile)
}))

vi.mock('@/store/notifications', () => ({ notify: vi.fn(), notifyError: (...args: unknown[]) => notifyError(...args) }))

const PROFILE = 'researcher'

function seed(skill: SkillInfo) {
  queryClient.setQueryData<SkillInfo[]>(skillsQueryKey(PROFILE), [skill])
}

// Reads the row from the list cache like the real catalog does (a disabled observer:
// optimistic writes and rollbacks re-render it, nothing refetches).
function Harness({ name }: { name: string }) {
  const { data } = useQuery<SkillInfo[]>({ enabled: false, queryFn: () => [], queryKey: skillsQueryKey(PROFILE) })
  const skill = data?.find(row => row.name === name)

  return skill ? <SkillDetail onArchive={() => {}} onEdit={() => {}} profile={PROFILE} skill={skill} /> : null
}

function renderDetail(name: string) {
  render(
    <QueryClientProvider client={queryClient}>
      <Harness name={name} />
    </QueryClientProvider>
  )
}

const lockedOf = (name: string) =>
  queryClient.getQueryData<SkillInfo[]>(skillsQueryKey(PROFILE))?.find(row => row.name === name)?.locked

describe('SkillDetail lock control', () => {
  beforeEach(() => {
    setSkillLocked.mockReset()
    notifyError.mockReset()
    queryClient.clear()
  })

  afterEach(() => cleanup())

  it('shows the installed manifest next to the local instructions', async () => {
    seed({ category: 'x', description: '', enabled: true, name: 'local', provenance: 'agent' })
    renderDetail('local')
    expect((await screen.findByText('notes.md')).closest('details')?.textContent).toContain('references')
    expect(screen.getByText(/body/)).toBeTruthy()
  })

  it('keeps a warning above a truncated tree even without dependency filenames', () => {
    const { rerender } = render(<SkillFiles files={['SKILL.md']} nodeModulesDirs={['node_modules']} truncated />)
    expect(screen.getByRole('alert').textContent).toContain('Review')
    expect(screen.getByText('node_modules/')).toBeTruthy()
    expect(screen.getByText('Some files or folders are not shown. This list may omit node_modules folders.')).toBeTruthy()
    rerender(<SkillFiles files={['scripts\\node_modules\\pkg\\index.js']} />)
    expect(screen.getByRole('alert').textContent).toContain('node_modules')
    expect(screen.getByText('index.js')).toBeTruthy()
    rerender(<SkillFiles files={['node_modules.md', 'scripts/no_node_modules/index.js']} />)
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('warns when the adapter says the fetched bundle may be incomplete', () => {
    render(<SkillFiles complete={false} files={['SKILL.md', 'scripts/run.py']} />)
    expect(
      screen.getByText(
        'Some files could not be fetched from the source, so this list may be incomplete. Files not shown here were not reviewed.'
      )
    ).toBeTruthy()
  })

  it('shows no completeness warning when the bundle fetched everything', () => {
    render(<SkillFiles complete files={['SKILL.md', 'scripts/run.py']} />)
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.queryByText(/could not be fetched/)).toBeNull()
  })

  it('shows hidden and dependency paths collapsed without hiding regular scripts', () => {
    render(<SkillFiles files={['.hidden/run.sh', 'venv/run.py', 'site-packages/pkg.py', 'scripts/example.py']} />)
    for (const name of ['.hidden/', 'venv/', 'site-packages/']) {
      expect(screen.getByText(name).closest('details')?.open).toBe(false)
    }
    expect(screen.getByText('scripts/').closest('details')?.open).toBe(true)
  })

  it('locks any provenance (bundled here) with the scoped profile', async () => {
    seed({ category: 'x', description: '', enabled: true, locked: false, name: 'arxiv', provenance: 'bundled' })
    setSkillLocked.mockResolvedValue({ locked: true, name: 'arxiv', ok: true })
    renderDetail('arxiv')

    const toggle = screen.getByRole('button', { name: /lock/i })
    expect(toggle.getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(toggle)

    await waitFor(() => expect(setSkillLocked).toHaveBeenCalledWith('arxiv', true, PROFILE))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /locked/i }).getAttribute('aria-pressed')).toBe('true')
    )
    expect(lockedOf('arxiv')).toBe(true)
  })

  it('rolls the optimistic flip back and reports when the write fails', async () => {
    seed({ category: 'x', description: '', enabled: true, locked: true, name: 'mine', provenance: 'agent' })
    setSkillLocked.mockRejectedValue(new Error('not writable'))
    renderDetail('mine')

    fireEvent.click(screen.getByRole('button', { name: /locked/i }))

    await waitFor(() => expect(setSkillLocked).toHaveBeenCalledWith('mine', false, PROFILE))
    await waitFor(() => expect(notifyError).toHaveBeenCalled())
    expect(lockedOf('mine')).toBe(true)
    expect(screen.getByRole('button', { name: /locked/i }).getAttribute('aria-pressed')).toBe('true')
  })
})
