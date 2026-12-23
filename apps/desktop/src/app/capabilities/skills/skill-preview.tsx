import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { type ProfileScope, profileScopeKey } from '@/api/client'
import { previewSkillHub } from '@/api/skills'
import { Button } from '@/components/ui/button'
import { GlyphSpinner } from '@/components/ui/glyph-spinner'
import { useI18n } from '@/i18n'

import { CatalogAlert } from '../catalog/catalog-alert'

import { SkillFiles } from './skill-files'

/** The list selects its first result automatically. Only an explicit preview
 * or opening a detail dialog should cause a hub lookup. */
export function SkillPreview({ dialog, identifier, profile, sourceUrl }: {
  dialog?: boolean
  identifier: string
  profile: ProfileScope
  sourceUrl: string | null
}) {
  const { t } = useI18n()
  const [requested, setRequested] = useState(false)
  const query = useQuery({
    queryKey: ['skill-preview', profileScopeKey(profile), identifier],
    queryFn: () => previewSkillHub(identifier, profile),
    enabled: dialog || requested,
    staleTime: 5 * 60_000,
    retry: false
  })

  if (!dialog && !requested) {
    return <Button onClick={() => setRequested(true)} size="sm" variant="secondary">{t.skills.hub.preview} SKILL.md</Button>
  }

  if (query.isPending) {
    return <GlyphSpinner ariaLabel={t.preview.loading} />
  }

  if (query.isError) {
    return <CatalogAlert onRetry={() => void query.refetch()} retryLabel={t.catalog.retry} title={t.skills.hub.previewFailed} />
  }

  return (
    <>
      <SkillFiles files={query.data.files} sourceUrl={sourceUrl} />
      <section className="min-w-0 space-y-2">
        <h4 className="text-xs font-medium">SKILL.md</h4>
        {/* Uninstalled instructions are untrusted. Show the complete source as inert text. */}
        <pre className="whitespace-pre-wrap wrap-anywhere font-mono text-xs leading-relaxed text-(--ui-text-secondary)" data-selectable-text="true">
          {query.data.skill_md || t.skills.hub.noReadme}
        </pre>
      </section>
    </>
  )
}
