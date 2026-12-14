import AssistantPanel from './AssistantPanel'
import EditorPanel from './EditorPanel'
import ModelComparison from './ModelComparison'

export default function WorkspaceLayout({
  activeFile,
  axesEnabled,
  editorRef,
  files,
  gridEnabled,
  onAxesToggle,
  onChange,
  onGenerateReport,
  onGridToggle,
  onNewFile,
  onNotice,
  onCadSourceGenerated,
  onReconstructionChange,
  onSelectFile,
  reconstruction,
  resetKey,
  showAssistant,
}) {
  return (
    <main
      className={`ws-workspace-grid${showAssistant ? '' : ' ws-workspace-grid--assistant-hidden'}`}
    >
      <EditorPanel
        activeFile={activeFile}
        editorRef={editorRef}
        files={files}
        onChange={onChange}
        onNewFile={onNewFile}
        onSelectFile={onSelectFile}
      />
      <ModelComparison
        axesEnabled={axesEnabled}
        gridEnabled={gridEnabled}
        onAxesToggle={onAxesToggle}
        onGenerateReport={onGenerateReport}
        onGridToggle={onGridToggle}
        onNotice={onNotice}
        reconstruction={reconstruction}
        resetKey={resetKey}
      />
      {showAssistant && (
        <AssistantPanel
          onNotice={onNotice}
          onCadSourceGenerated={onCadSourceGenerated}
          onReconstructionChange={onReconstructionChange}
          reconstruction={reconstruction}
        />
      )}
    </main>
  )
}
