import { Codicon } from '@/components/ui/codicon'
import { useI18n } from '@/i18n'
import { ExternalLink } from '@/lib/external-link'

const MAX_FOLDER_DEPTH = 64

interface Directory {
  folders: Map<string, Directory>
  files: string[]
}

function directory(): Directory {
  return { folders: new Map(), files: [] }
}

function fileTree(files: string[]) {
  const root = directory()

  for (const path of [...files].sort()) {
    const parts = path.replaceAll('\\', '/').split('/')

    if (parts.length > MAX_FOLDER_DEPTH || parts.some(part => !part || part === '.' || part === '..')) {
      continue
    }

    const name = parts.pop()!
    let current = root

    for (const part of parts) {
      const child = current.folders.get(part) ?? directory()

      current.folders.set(part, child)
      current = child
    }

    current.files.push(name)
  }

  return root
}

function FileList({ node, base }: { node: Directory; base?: string }) {
  return (
    <ul className="m-0 list-none p-0">
      {node.files.map(name => (
        <li className="flex items-center gap-1.5 py-0.5" key={name}>
          <Codicon className="shrink-0" name="file" size="0.875rem" />
          {base ? <ExternalLink href={`${base}/${encodeURIComponent(name)}`}>{name}</ExternalLink> : name}
        </li>
      ))}
      {[...node.folders].map(([name, child]) => (
        <li key={`${name}/`}>
          <details open>
            <summary className="cursor-pointer py-0.5">{name}/</summary>
            <div className="pl-4">
              <FileList base={base && `${base}/${encodeURIComponent(name)}`} node={child} />
            </div>
          </details>
        </li>
      ))}
    </ul>
  )
}

/** Only public GitHub directories have a known per-file destination. Local and
 * provider manifests are display data, never paths for the desktop filesystem. */
export function SkillFiles({ files, sourceUrl, truncated }: {
  files?: string[]
  sourceUrl?: string | null
  truncated?: boolean
}) {
  const { t } = useI18n()

  if (!files?.length) {
    return null
  }

  // A branch can move between preview and click. Only link files at an immutable revision.
  const base = sourceUrl?.match(/^https:\/\/github\.com\/[^/]+\/[^/]+\/tree\/[a-f\d]{40}\//i)
    ? sourceUrl.replace('/tree/', '/blob/')
    : undefined

  return (
    <section className="min-w-0 space-y-2 text-xs" data-selectable-text="true">
      <h4 className="font-medium">{t.skills.hub.files} ({files.length})</h4>
      <div className="max-h-64 overflow-auto font-mono wrap-anywhere text-(--ui-text-secondary)">
        <FileList base={base} node={fileTree(files)} />
      </div>
      {truncated && <p>{t.preview.truncated}</p>}
    </section>
  )
}
