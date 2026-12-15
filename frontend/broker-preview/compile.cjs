// A single same-origin script, built with the project's existing TypeScript and React.
const ts = require('typescript')
const fs = require('node:fs')
const source = fs.readFileSync('preview.tsx', 'utf8')
const result = ts.transpileModule(source, {
  fileName: 'preview.tsx',
  compilerOptions: { jsx: ts.JsxEmit.React, target: ts.ScriptTarget.ES2020 },
  reportDiagnostics: true,
})
if (result.diagnostics?.length) throw new Error('Check preview.tsx with tsc.')
process.stdout.write(result.outputText)
