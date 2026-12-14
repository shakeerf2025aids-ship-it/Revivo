import { useMemo } from 'react'
import { AlertCircle, Code2, ShieldAlert } from 'lucide-react'
import CodeEditor from '../editor/CodeEditor'
import EditorTabs from '../editor/EditorTabs'

export default function EditorPanel({
  activeFile,
  editorRef,
  files,
  onChange,
  onNewFile,
  onSelectFile,
}) {
  const activeCode = files[activeFile] ?? ''
  const lineCount = useMemo(() => activeCode.split('\n').length, [activeCode])

  return (
    <section aria-label="OpenSCAD Editor" className="ws-panel ws-editor-panel">
      <div className="ws-panel-heading ws-editor-heading">
        <div className="ws-panel-title">
          <Code2 aria-hidden="true" size={17} />
          <h2>OpenSCAD Editor</h2>
        </div>
        <span className="ws-illustrative-tag">SAMPLE SCRIPT</span>
      </div>

      <EditorTabs
        activeFile={activeFile}
        files={files}
        onNewFile={onNewFile}
        onSelect={onSelectFile}
      />

      <div className="ws-editor-source-note">
        <AlertCircle aria-hidden="true" size={13} />
        Illustrative code only · dimensions are not measured
      </div>

      <CodeEditor
        editorRef={editorRef}
        onChange={onChange}
        value={activeCode}
      />

      <div className="ws-editor-status">
        <span>{lineCount} lines</span>
        <span>OpenSCAD · local text</span>
        <span>UTF-8</span>
      </div>
      <div className="ws-validation-note">
        <ShieldAlert aria-hidden="true" size={14} />
        <span>
          Validation unavailable. Code is editable but is never executed here.
        </span>
      </div>
    </section>
  )
}
