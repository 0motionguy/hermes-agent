import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { type ProfileScope, profileScopeKey } from '@/api/client'
import { previewSkillHub } from '@/api/skills'
import { Button } from '@/components/ui/button'
import { GlyphSpinner } from '@/components/ui/glyph-spinner'
import { useI18n } from '@/i18n'
import { ExternalLink } from '@/lib/external-link'

import { CatalogAlert } from '../catalog/catalog-alert'

import { SkillFiles } from './skill-files'

interface PreviewTarget {
  identifier: string
  profile: ProfileScope
}

function useSkillPreview({ identifier, profile }: PreviewTarget, enabled: boolean) {
  return useQuery({
    queryKey: ['skill-preview', profileScopeKey(profile), identifier],
    queryFn: async () => {
      const preview = await previewSkillHub(identifier, profile)

      // A failed bundle fetch can still return HTTP 200 with the index metadata.
      if (!preview.skill_md && !preview.files?.length) {
        throw new Error('Empty skill bundle')
      }

      return preview
    },
    enabled,
    staleTime: 5 * 60_000,
    retry: false
  })
}

function resolvedDirectory(url?: string | null) {
  return url && /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/tree\/[\w.-]+\/[^?#\\]+$/.test(url) ? url : null
}

/** Observe the same bundle without initiating a request from the header. */
export function SkillSourceLink({ fallback, ...target }: PreviewTarget & { fallback: string | null }) {
  const { t } = useI18n()
  const { data } = useSkillPreview(target, false)
  const href = resolvedDirectory(data?.source_url) ?? fallback

  return href ? <ExternalLink href={href} showExternalIcon>{t.catalog.source}</ExternalLink> : null
}

/** The list selects its first result automatically. Only an explicit preview
 * or opening a detail dialog should cause a hub lookup. */
export function SkillPreview({ dialog, ...target }: PreviewTarget & { dialog?: boolean }) {
  const { t } = useI18n()
  const [requested, setRequested] = useState(false)
  const query = useSkillPreview(target, Boolean(dialog || requested))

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
      <SkillFiles complete={query.data.complete} files={query.data.files} sourceUrl={resolvedDirectory(query.data.source_url)} />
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
