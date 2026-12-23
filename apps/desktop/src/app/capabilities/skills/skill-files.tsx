import { Codicon } from '@/components/ui/codicon'
import { useI18n } from '@/i18n'
import { ExternalLink } from '@/lib/external-link'
import { AlertTriangle } from '@/lib/icons'

const MAX_FOLDER_DEPTH = 64
const collapsedFolders = new Set(['venv', 'site-packages', 'node_modules', '__pycache__'])

interface Directory {
  folders: Map<string, Directory>
  files: string[]
}

function directory(): Directory {
  return { folders: new Map(), files: [] }
}

function fileTree(files: string[], nodeModulesDirs: string[]) {
  const root = directory()
  let omitted = false
  let bundled = nodeModulesDirs.length > 0

  for (const path of [...nodeModulesDirs.map(dir => `${dir}/`), ...files].sort()) {
    const parts = path.replaceAll('\\', '/').split('/')

    const name = parts.pop()!

    if (parts.some(part => part.toLowerCase() === 'node_modules')) {
      bundled = true
    }

    if (parts.length >= MAX_FOLDER_DEPTH || parts.some(part => !part || part === '.' || part === '..')) {
      omitted = true
      continue
    }

    let current = root

    for (const part of parts) {
      const child = current.folders.get(part) ?? directory()

      current.folders.set(part, child)
      current = child
    }

    if (name && name !== '.' && name !== '..') {
      current.files.push(name)
    }
  }

  return { root, bundled, omitted }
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
          {child.files.length || child.folders.size ? (
            <details open={!name.startsWith('.') && !collapsedFolders.has(name.toLowerCase())}>
              <summary className="cursor-pointer py-0.5">{name}/</summary>
              <div className="pl-4">
                <FileList base={base && `${base}/${encodeURIComponent(name)}`} node={child} />
              </div>
            </details>
          ) : (
            <span className="flex items-center gap-1.5 py-0.5"><Codicon name="folder" size="0.875rem" />{name}/</span>
          )}
        </li>
      ))}
    </ul>
  )
}

/** Only public GitHub directories have a known per-file destination. Local and
 * provider manifests are display data, never paths for the desktop filesystem. */
export function SkillFiles({ files = [], nodeModulesDirs = [], sourceUrl, truncated, complete = true }: {
  files?: string[]
  nodeModulesDirs?: string[]
  sourceUrl?: string | null
  truncated?: boolean
  complete?: boolean
}) {
  const { t } = useI18n()

  if (!files.length && !nodeModulesDirs.length && !truncated && complete) {
    return null
  }

  const { root, bundled, omitted } = fileTree(files, nodeModulesDirs)

  // A branch can move between preview and click. Only link files at an immutable revision.
  const base = sourceUrl?.match(/^https:\/\/github\.com\/[^/]+\/[^/]+\/tree\/[a-f\d]{40}\//i)
    ? sourceUrl.replace('/tree/', '/blob/')
    : undefined

  return (
    <section className="min-w-0 space-y-2 text-xs" data-selectable-text="true">
      <h4 className="font-medium">{t.skills.hub.files} ({files.length})</h4>
      {bundled && (
        <p className="flex items-start gap-1.5 leading-relaxed text-foreground" role="alert">
          <AlertTriangle aria-hidden className="mt-0.5 size-3.5 shrink-0 text-ds-warning" />
          <span>{t.catalog.nodeModulesWarning}</span>
        </p>
      )}
      {!complete && (
        <p className="flex items-start gap-1.5 leading-relaxed text-foreground" role="alert">
          <AlertTriangle aria-hidden className="mt-0.5 size-3.5 shrink-0 text-ds-warning" />
          <span>{t.catalog.incompleteBundle}</span>
        </p>
      )}
      <div className="max-h-64 overflow-auto font-mono wrap-anywhere text-(--ui-text-secondary)">
        <FileList base={base} node={root} />
      </div>
      {(truncated || omitted) && <p>{t.catalog.partialFileList}</p>}
    </section>
  )
}
