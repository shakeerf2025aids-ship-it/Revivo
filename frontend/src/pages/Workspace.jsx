import { useEffect, useRef, useState } from 'react'
import WorkspaceHeader from '../components/workspace/WorkspaceHeader'
import WorkspaceLayout from '../components/workspace/WorkspaceLayout'
import WorkspaceToolbar from '../components/workspace/WorkspaceToolbar'
import { getApiUrl } from '../services/api'
import './workspace.css'

const initialFiles = {
  'bracket.scad': `/*
 * Illustrative sample only. These values are not measured dimensions.
 * This editor does not execute OpenSCAD code.
 */
length = 100;
width = 60;
height = 50;
thickness = 8;
hole_diameter = 18;

module base_plate() {
  difference() {
    cube([length, width, thickness], center = true);
    for (x = [-length / 2 + 15, length / 2 - 15]) {
      translate([x, 0, 0])
        cylinder(h = thickness + 1, d = hole_diameter, center = true);
    }
  }
}

module mounting_lug() {
  difference() {
    cube([width / 2, thickness, height], center = true);
    translate([0, 0, height / 3])
      rotate([90, 0, 0])
        cylinder(h = thickness + 1, d = hole_diameter, center = true);
  }
}

union() {
  base_plate();
  translate([0, -width / 2 + thickness / 2, height / 2])
    mounting_lug();
}
`,
  'mounting_v2.scad': `/*
 * Alternate illustrative concept only.
 * No verified dimensions, material, or analysis are associated with this file.
 */
plate_length = 100;
plate_width = 60;
plate_thickness = 8;
lug_height = 50;
mount_hole_diameter = 18;

module concept_plate() {
  difference() {
    cube([plate_length, plate_width, plate_thickness], center = true);
    for (x = [-35, 35]) {
      translate([x, 0, 0])
        cylinder(h = plate_thickness + 1, d = mount_hole_diameter, center = true);
    }
  }
}

module concept_lug() {
  difference() {
    cube([plate_width / 2, plate_thickness, lug_height], center = true);
    translate([0, 0, lug_height / 3])
      rotate([90, 0, 0])
        cylinder(h = plate_thickness + 1, d = mount_hole_diameter, center = true);
  }
}

concept_plate();
translate([0, -plate_width / 2, lug_height / 2])
  concept_lug();
`,
}

export default function Workspace() {
  const [files, setFiles] = useState(initialFiles)
  const [activeFile, setActiveFile] = useState('bracket.scad')
  const [isSaved, setIsSaved] = useState(true)
  const [gridEnabled, setGridEnabled] = useState(true)
  const [axesEnabled, setAxesEnabled] = useState(true)
  const [modelFormat, setModelFormat] = useState('OpenSCAD')
  const [showAssistant, setShowAssistant] = useState(true)
  const [activeReconstruction, setActiveReconstruction] = useState(null)
  const [resetKey, setResetKey] = useState(0)
  const [notice, setNotice] = useState('')
  const editorRef = useRef(null)
  const openFileRef = useRef(null)
  const commandHandlerRef = useRef(null)
  const saveHandlerRef = useRef(null)

  useEffect(() => {
    if (!notice) return undefined

    const timeout = window.setTimeout(() => setNotice(''), 3800)
    return () => window.clearTimeout(timeout)
  }, [notice])

  useEffect(() => {
    function handleShortcut(event) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault()
        saveHandlerRef.current?.()
        return
      }

      if (event.key === 'F5' || event.key === 'F6') {
        event.preventDefault()
        commandHandlerRef.current?.(event.key === 'F5' ? 'preview' : 'render')
      }
    }

    window.addEventListener('keydown', handleShortcut, true)
    return () => window.removeEventListener('keydown', handleShortcut, true)
  }, [])

  function createNewProject() {
    const fileName = 'bracket.scad'
    setFiles({ [fileName]: initialFiles[fileName] })
    setActiveFile(fileName)
    setIsSaved(false)
    setNotice('New local project created. Save downloads a local .scad copy.')
  }

  function createEditorTab() {
    let index = 1
    let fileName = `untitled-${index}.scad`
    while (Object.hasOwn(files, fileName)) {
      index += 1
      fileName = `untitled-${index}.scad`
    }
    setFiles((current) => ({ ...current, [fileName]: '// New illustrative OpenSCAD file\n' }))
    setActiveFile(fileName)
    setIsSaved(false)
  }

  async function handleOpenFile(event) {
    const file = event.target.files?.[0]
    if (!file) return

    try {
      const contents = await file.text()
      setFiles((current) => ({ ...current, [file.name]: contents }))
      setActiveFile(file.name)
      setIsSaved(true)
      setNotice(`${file.name} opened locally. No upload or analysis was performed.`)
    } catch (error) {
      setNotice(
        error instanceof Error
          ? `Unable to read the selected file: ${error.message}`
          : 'Unable to read the selected file.',
      )
    } finally {
      event.target.value = ''
    }
  }

  function saveProject() {
    const contents = files[activeFile]
    if (typeof contents !== 'string') {
      setNotice('There is no active source file to save.')
      return
    }

    try {
      const blob = new Blob([contents], { type: 'text/plain;charset=utf-8' })
      const downloadUrl = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = downloadUrl
      link.download = activeFile.endsWith('.scad') ? activeFile : `${activeFile}.scad`
      link.hidden = true
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000)
      setIsSaved(true)
      setNotice(`Saved a local source copy as ${link.download}.`)
    } catch (error) {
      setNotice(
        error instanceof Error
          ? `Unable to save the local source file: ${error.message}`
          : 'Unable to save the local source file.',
      )
    }
  }

  function runEditorAction(action) {
    if (!editorRef.current) {
      setNotice('The code editor is still loading.')
      return
    }

    editorRef.current.trigger('workspace-toolbar', action, null)
  }

  async function toggleFullscreen() {
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen()
      } else {
        await document.documentElement.requestFullscreen()
      }
    } catch {
      setNotice('Fullscreen mode is unavailable in this browser.')
    }
  }

  function handleCommand(command) {
    switch (command) {
      case 'new':
        createNewProject()
        break
      case 'open':
        openFileRef.current?.click()
        break
      case 'save':
        saveProject()
        break
      case 'undo':
        runEditorAction('undo')
        break
      case 'redo':
        runEditorAction('redo')
        break
      case 'grid':
        setGridEnabled((enabled) => !enabled)
        break
      case 'reset-view':
        setResetKey((current) => current + 1)
        break
      case 'toggle-assistant':
        setShowAssistant((visible) => !visible)
        break
      case 'fullscreen':
        void toggleFullscreen()
        break
      case 'minimize':
        setNotice('Window minimising is not available in a browser workspace.')
        break
      case 'preview':
      case 'render':
        setNotice('OpenSCAD preview and rendering are not available in this milestone.')
        break
      case 'export':
        if (
          activeReconstruction?.status === 'completed' &&
          activeReconstruction?.available_formats?.length > 0
        ) {
          const preferredFormat = activeReconstruction.available_formats.includes('stl')
            ? 'stl'
            : activeReconstruction.available_formats[0]
          window.open(
            getApiUrl(
              `/api/reconstructions/${activeReconstruction.reconstruction_id}/model?format=${preferredFormat}`,
            ),
            '_blank',
            'noopener',
          )
          setNotice(`Downloading reconstructed ${preferredFormat.toUpperCase()} mesh.`)
        } else {
          setNotice('No reconstructed mesh is available to export yet.')
        }
        break
      case 'redesign':
        setNotice('Redesign analysis will be available in the next development milestone.')
        break
      case 'about':
        setNotice(
          'RIVIVO Workspace: Gemini Vision image analysis is connected. CAD execution, FEM simulation, and engineering benchmarking are not implemented.',
        )
        break
      case 'report':
        if (activeReconstruction?.validation_report) {
          window.open(
            getApiUrl(
              `/api/reconstructions/${activeReconstruction.reconstruction_id}/validation-report.pdf`,
            ),
            '_blank',
            'noopener',
          )
          setNotice('Downloading Engineering Geometry Validation PDF report.')
        } else {
          setNotice('Run Engineering Geometry Validation on a completed 3D model before downloading the validation PDF report.')
        }
        break
      case 'format':
        setNotice(`${modelFormat} selected. Model conversion and export are not connected.`)
        break
      default:
        setNotice('This workspace action is not available in this milestone.')
    }
  }

  function handleCadSourceGenerated(fileName, source) {
    setFiles((current) => ({ ...current, [fileName]: source }))
    setActiveFile(fileName)
    setIsSaved(true)
  }

  function updateActiveCode(nextCode) {
    setFiles((current) => ({ ...current, [activeFile]: nextCode }))
    setIsSaved(false)
  }

  function changeFormat(nextFormat) {
    setModelFormat(nextFormat)
    setNotice(`${nextFormat} selected. Model conversion and export are not connected.`)
  }

  commandHandlerRef.current = handleCommand
  saveHandlerRef.current = saveProject

  return (
    <div className="ws-app">
      <WorkspaceHeader
        isSaved={isSaved}
        onCommand={handleCommand}
        projectName={activeFile}
      />
      <WorkspaceToolbar
        gridEnabled={gridEnabled}
        modelFormat={modelFormat}
        onCommand={handleCommand}
        onFormatChange={changeFormat}
      />
      <input
        accept=".scad,.txt"
        aria-label="Open local OpenSCAD project"
        className="ws-visually-hidden"
        onChange={handleOpenFile}
        ref={openFileRef}
        type="file"
      />
      <WorkspaceLayout
        activeFile={activeFile}
        axesEnabled={axesEnabled}
        editorRef={editorRef}
        files={files}
        gridEnabled={gridEnabled}
        onAxesToggle={() => setAxesEnabled((enabled) => !enabled)}
        onChange={updateActiveCode}
        onGenerateReport={() => handleCommand('report')}
        onGridToggle={() => handleCommand('grid')}
        onNewFile={createEditorTab}
        onNotice={setNotice}
        onCadSourceGenerated={handleCadSourceGenerated}
        onReconstructionChange={setActiveReconstruction}
        onSelectFile={setActiveFile}
        reconstruction={activeReconstruction}
        resetKey={resetKey}
        showAssistant={showAssistant}
      />
      {notice && (
        <div aria-live="polite" className="ws-notice" role="status">
          {notice}
        </div>
      )}
    </div>
  )
}