import Editor from '@monaco-editor/react'

const languageId = 'rivivo-openscad'

function configureMonaco(monaco) {
  if (!monaco.languages.getLanguages().some((language) => language.id === languageId)) {
    monaco.languages.register({ id: languageId })
    monaco.languages.setMonarchTokensProvider(languageId, {
      keywords: [
        'module',
        'function',
        'if',
        'else',
        'for',
        'intersection_for',
        'let',
        'each',
        'assert',
        'echo',
        'true',
        'false',
        'children',
      ],
      builtins: [
        'cube',
        'cylinder',
        'sphere',
        'translate',
        'rotate',
        'scale',
        'difference',
        'union',
        'intersection',
        'linear_extrude',
        'rotate_extrude',
        'mirror',
        'color',
        'polygon',
        'polyhedron',
        'hull',
        'minkowski',
      ],
      tokenizer: {
        root: [
          [/\/\/.*$/, 'comment'],
          [/\/\*/, 'comment', '@comment'],
          [/"([^"\\]|\\.)*"/, 'string'],
          [/\b\d+(\.\d+)?\b/, 'number'],
          [
            /[a-zA-Z_]\w*/,
            {
              cases: {
                '@keywords': 'keyword',
                '@builtins': 'type',
                '@default': 'identifier',
              },
            },
          ],
          [/[{}()[\]]/, '@brackets'],
          [/[=+\-*/<>!]+/, 'operator'],
        ],
        comment: [
          [/[^/*]+/, 'comment'],
          [/\*\//, 'comment', '@pop'],
          [/[/*]/, 'comment'],
        ],
      },
    })
  }

  monaco.editor.defineTheme('rivivo-openscad-theme', {
    base: 'vs-dark',
    inherit: true,
    rules: [
      { token: 'comment', foreground: '6FA755', fontStyle: 'italic' },
      { token: 'keyword', foreground: '12D8C6' },
      { token: 'type', foreground: '53BCE6' },
      { token: 'number', foreground: 'D8A85A' },
      { token: 'string', foreground: 'D99A70' },
      { token: 'operator', foreground: '9BB2BA' },
    ],
    colors: {
      'editor.background': '#071116',
      'editor.foreground': '#CFDADD',
      'editorLineNumber.foreground': '#52656B',
      'editorLineNumber.activeForeground': '#C8D9DD',
      'editorCursor.foreground': '#00E5CF',
      'editor.selectionBackground': '#12463F',
      'editorGutter.background': '#071116',
      'editorIndentGuide.background1': '#14292E',
    },
  })
}

export default function CodeEditor({ editorRef, onChange, value }) {
  return (
    <div aria-label="Editable illustrative OpenSCAD script" className="ws-code-editor">
      <Editor
        beforeMount={configureMonaco}
        height="100%"
        language={languageId}
        onChange={(nextValue) => onChange(nextValue ?? '')}
        onMount={(editor) => {
          editorRef.current = editor
        }}
        options={{
          accessibilitySupport: 'auto',
          automaticLayout: true,
          bracketPairColorization: { enabled: true },
          cursorBlinking: 'smooth',
          fontFamily: 'Consolas, "Courier New", monospace',
          fontSize: 12,
          lineNumbers: 'on',
          minimap: { enabled: false },
          padding: { top: 12, bottom: 12 },
          scrollBeyondLastLine: false,
          smoothScrolling: true,
          tabSize: 2,
          wordWrap: 'off',
        }}
        theme="rivivo-openscad-theme"
        value={value}
      />
    </div>
  )
}
